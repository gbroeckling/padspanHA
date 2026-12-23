// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview's maps, run: one device's marker never hides another's (the owner, 2026-12-14: "One beacon should
// never hide another, put both in the label"), and one a step from another keeps its own spot (2026-12-22: "In a large
// room with lots of space for individual location spotting of beacons, you code grabs a bunch and puts them together.
// Kinda killing the purpose of the software. You need an in between step where beacons not right on top of each other
// still can be displayed"). Both maps go by marker_groups.js layoutMarks, the Atlas's rule.
//
// The Tilted map (overview.js), the real render:
//   spot    a followed phone and a followed beacon 5 cm from it (away): their dots overlap, so one chip of 2 that
//           names both beside it (the phone first) and in its hover (the beacon marked away); neither name is drawn
//           on its own while it is shut
//   open    a tap opens it (the click handler) and the map draws both round it, each its own marker with its name and
//           a dashed line back to its own spot; a tap again shuts it
//   alone   a car far from both: its own dot, plate and badge, as always
//   house   the owner's four living-room tags at his spots of 12-22 20:30 and at his Overview's size on the screen
//           (34 pixels a metre): each its own dot and name, the trailer's tag and the Pixel 0.32 m apart too (their
//           dots overlap by less than half); no name on another or on a dot. They were one list of four.
//   size    a screen twice and a half as wide: all four on their own
//   steady  what the map drew last time (ctx.state._ovMarkMemo): a pair that was one chip stays one a little apart
//   zoomed  in a host that zooms the map itself (Pure Live), the markers are laid out for the size they show at
// The Flat map (plan_viewer.js), the real render, five tagged devices in one room (it fans them round the room's
// middle):
//   flat apart  at a desktop size and on a phone zoomed out to half, five dots, five names, none on another (they
//               were one list of five)
//   flat chip   on a map so small their dots are on top of each other: one chip naming the first and how many more;
//               opened, five round it, each named; the dots the same size on the screen at any zoom
//   flat zoom   a wheel zooms it in: laid out again for the size it shows at, the chip parting into five; one watch
//               on the map's box (not on each drawing in it) lays a new drawing out when the box is sized; what the
//               map drew at one size holds nothing together at another (its memo goes by how wide it shows)
//   flat tap    a tap on the chip opens it and shuts it; the drag box holds the pointer only once it moves (held
//               from the press, Chrome sent every tap to the box and none reached a device or a chip); a mouse let go
//               where the box never heard it ends the drag at its next move
// The rule itself (marker_groups.js): dots that overlap by more than half are a group, a chain is one, apart ones are
// not; a chip bigger than a dot takes in a dot whose middle it covers; present before away; a badge under a dot only
// where it is clear; a name inside the map's edges, and where it stood last time while that is clear.
//
// usage: overview_marker_groups.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: overview_marker_groups.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const OV = await import(pathToFileURL(join(WWW, "views", "overview.js")).href);
const PV = await import(pathToFileURL(join(WWW, "views", "plan_viewer.js")).href);
const MG = await import(pathToFileURL(join(WWW, "views", "marker_groups.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = cases[name] === false ? false : !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; } };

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
const unesc = (s) => String(s).replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
const reEsc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const hit = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
const AWAY_KINDS = ["ble", "ibeacon", "private_ble"];

/** A context for the Overview: these objects, these followed, this house; every element hostW wide. */
function makeCtx(objects, followed, model, extraState = {}, settings = {}){
  const F = new Set(followed);
  const state = {
    view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "advanced",
    timing: {}, buildId: "t", appVersion: "0.0.0-t",
    live: { snapshot: { objects: { list: objects, summary: { total: objects.length } }, ble: { radios: [], advertisements: [] }, rooms: [], tags: [], data_mode: "live" } },
    model, maps: { list: [] },
    settings: { data_mode: "live", overview_persistent_pins: false, overview_2d_mode: false, hidden_map_ids: [], followed_addrs: [...F], ...settings },
    roomTagMap: {}, calibration: { points: [] }, _ctx: {}, ...extraState,
  };
  const helpers = { el, esc: (s) => String(s ?? ""), pill: (t) => el("span", {}, String(t ?? "")), HELP: {}, radioShortId: (s) => String(s || "").slice(-5),
    awayTimeoutS: () => 300, isAway: (o, t) => AWAY_KINDS.includes(o.kind) && typeof o.age_s === "number" && o.age_s > t,
    radioName: () => "", scannerStatus: () => "ok", roomColor: () => "#52b788", mapImageUrl: () => "",
    helpBtn: () => el("button", {}, "?"), scannerAddrs: () => new Set(), isScanner: () => false };
  const shown = [];
  const actions = { renderRooms: () => {}, renderNav: () => {}, callWS: async () => ({}), wsCall: async () => ({}),
    calibrationGet: async () => ({ points: [] }), followedHas: (k) => F.has(k), settingsSet: async () => ({}),
    showObjectDetail: (o) => shown.push(o.key) };
  const ctx = new Proxy({
    hass: { states: {}, connection: { sendMessagePromise: async () => ({}) } }, state,
    helpers: new Proxy(helpers, { get: (t, k) => (k in t ? t[k] : recorder()) }),
    actions: new Proxy(actions, { get: (t, k) => (k in t ? t[k] : recorder()) }),
    toast: () => {},
  }, { get: (t, k) => (k in t ? t[k] : recorder()) });
  return { ctx, state, shown };
}

/** The Tilted map drawn for real: its svg and the element it is drawn in (its click handler on it). hostZoom: a host
 *  that zooms the map itself (Pure Live) shows its svg that many times as wide as it was built for. */
async function tilted(objects, followed, model, hostW = 800, extraState = {}, hostZoom = 1){
  const { ctx, state } = makeCtx(objects, followed, model, extraState);
  const made = [];
  const realCreate = document.createElement;
  const shownSvg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  shownSvg.getBoundingClientRect = () => ({ x: 0, y: 0, left: 0, top: 0, width: hostW * hostZoom, height: 600, right: hostW * hostZoom, bottom: 600 });
  // The map's own box (overview.js isoDiv): its svg is the one on the screen at the host's zoom.
  const isMapBox = (n) => String(n.style.cssText || "").includes("overflow:auto;border-radius:8px;background:#071008;padding:8px");
  document.createElement = (t) => {
    const n = realCreate(t); n.clientWidth = hostW; made.push(n);
    if (hostZoom !== 1) { const qs = n.querySelector.bind(n); n.querySelector = (sel) => (sel === "svg" && isMapBox(n) ? shownSvg : qs(sel)); }
    return n;
  };
  try { OV.render(ctx); await flush(); } finally { document.createElement = realCreate; }
  const host = made.filter(n => (n.innerHTML || "").includes("<svg") && (n.innerHTML || "").includes("data-obj-key")).pop();
  return { svg: host ? host.innerHTML : "", host, state };
}
/** What a Tilted map shows: its annotation scale, the chips, and each marker by key (anchor, inner markup). */
function readTilted(svg){
  const k = Number((/data-ann-k="([\d.]+)"/.exec(svg) || [])[1] || 1);
  const vb = (/viewBox="([^"]+)"/.exec(svg) || [])[1];
  const layer = svg.slice(Math.max(0, svg.indexOf("ISO_OBJECTS_START")));
  const chips = [...layer.matchAll(/<g data-obj-key="(grp:[^"]+)" data-group="(\d+)" data-group-key="[^"]+" data-tip="([^"]*)"[^>]*data-ann="(-?\d+) (-?\d+)"/g)]
    .map(m => ({ key: unesc(m[1]), n: +m[2], say: unesc(m[3]), at: [+m[4], +m[5]] }));
  const marker = (key) => {
    const m = new RegExp(`<g data-obj-key="${reEsc(key)}" data-tip=[^>]*data-ann="(-?\\d+) (-?\\d+)"[^>]*>([\\s\\S]*?)</g>`).exec(layer);
    if (!m) return null;
    const at = [+m[1], +m[2]], body = m[3];
    // Its name plate as drawn (in the marker's units round its anchor, so k times as far out on the map).
    const pm = /<rect x="(-?[\d.]+)" y="(-?[\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="3" fill="#071008" opacity="0.7"\/><text[^>]*>([^<]*)<\/text>/.exec(body);
    const toMap = (x, y) => [at[0] + (x - at[0]) * k, at[1] + (y - at[1]) * k];
    let plate = null;
    if (pm) {
      const [x0, y0] = toMap(+pm[1], +pm[2]), [x1, y1] = toMap(+pm[1] + +pm[3], +pm[2] + +pm[4]);
      plate = { box: [x0, y0, x1, y1], text: unesc(pm[5]) };
    }
    return { at, body, plate, leg: /stroke-dasharray="3,2"/.test(body), leader: /data-name-leader=/.test(body),
             badge: /opacity="0.8"\/><text[^>]*>[^<]+<\/text>/.test(body) };
  };
  return { k, vb, layer, chips, marker };
}
// A followed marker's dot on the map: its radius (marker units, BEACON_F 0.7 of 11) times the annotation scale.
const DOT_MU = 7.7;

// ── the house: an Office and a Garage ───────────────────────────────────────
const OFFICE = {
  floors: [{ id: "main", name: "Main", level: 0 }],
  room_geometry_m: { Office: { type: "poly", floor_id: "main", points_m: [[0, 0], [5, 0], [5, 4], [0, 4]] },
                     Garage: { type: "poly", floor_id: "main", points_m: [[8, 0], [14, 0], [14, 6], [8, 6]] } },
  room_meta: { Office: {}, Garage: {} }, room_adjacency: {}, rf_barriers_m: [], light_positions_m: {}, beacon_positions_m: {},
  scanner_positions_m: {}, scanners: {}, map_transforms: {}, floor_elevations: { main: 0 },
};
const PHONE = { key: "irk:aa11", address: "7D:9E:B3:F2:39:94", kind: "private_ble", name: "Alex's iPhone", user_label: "Alex's iPhone",
                room: "Office", x_m: 2.5, y_m: 2.0, floor_id: "main", knn_confidence: 0.98, age_s: 1, rssi: -61, sources: [] };
const BOX = { key: "ble:48:87:2D:9D:D1:DB", address: "48:87:2D:9D:D1:DB", kind: "ble", name: "MaschineBOX", user_label: "MaschineBOX",
              room: "", last_room: "Office", x_m: 2.55, y_m: 2.05, floor_id: "main", knn_confidence: 0.69, age_s: 66000, rssi: -91, sources: [] };
const CAR = { key: "ibeacon:1b6295d5:3838:4949", address: "ibeacon:1b6295d5:3838:4949", kind: "ibeacon", name: "Tesla", user_label: "Tesla",
              room: "Garage", x_m: 11, y_m: 3, floor_id: "main", knn_confidence: 0.9, age_s: 2, rssi: -64, sources: [] };
const OFFICE_OBJS = [PHONE, BOX, CAR];
const GKEY = MG.groupKey([PHONE.key, BOX.key]);

await tryCase("drawn: the Tilted map has its object layer", async () => {
  const { svg } = await tilted(OFFICE_OBJS, OFFICE_OBJS.map(o => o.key), OFFICE);
  check("drawn: the Tilted map has its object layer", svg.includes("ISO_OBJECTS_START") && svg.includes("data-obj-key"), { len: svg.length });
});

await tryCase("spot: the phone and the box 5 cm apart are one chip of 2 that names both, the phone first, the box away", async () => {
  const { svg } = await tilted(OFFICE_OBJS, OFFICE_OBJS.map(o => o.key), OFFICE);
  const T = readTilted(svg), c = T.chips[0];
  const texts = [...T.layer.matchAll(/<text[^>]*>([^<]*)<\/text>/g)].map(m => unesc(m[1]));
  check("spot: the phone and the box 5 cm apart are one chip of 2 that names both, the phone first, the box away",
    T.chips.length === 1 && c.key === GKEY && c.n === 2 && /Alex's iPhone, MaschineBOX \(Away\)/.test(c.say)
    && !texts.includes("Alex's iPhone") && !texts.some(s => s.startsWith("MaschineBOX")) && !T.marker(PHONE.key) && !T.marker(BOX.key)
    && unesc((/<text data-group-name="[^"]+"[^>]*>([^<]*)<\/text>/.exec(T.layer) || [])[1] || "") === "Alex's iPhone, MaschineBOX",
    { chips: T.chips, texts });
});

await tryCase("open: a tap opens the chip, both drawn round it with their names and lines back; a tap again shuts it", async () => {
  const first = await tilted(OFFICE_OBJS, OFFICE_OBJS.map(o => o.key), OFFICE);
  // The map's own click handler, with the chip as what was tapped.
  const chip = { getAttribute: (a) => (a === "data-group-key" ? GKEY : null), closest: (sel) => (sel === "[data-group-key]" ? chip : null) };
  first.host.dispatchEvent({ type: "click", target: chip, preventDefault() {}, stopPropagation() {} });
  const openedByTap = first.state._ovOpenGroups instanceof Set && first.state._ovOpenGroups.has(GKEY);
  const { svg } = await tilted(OFFICE_OBJS, OFFICE_OBJS.map(o => o.key), OFFICE, 800, { _ovOpenGroups: first.state._ovOpenGroups });
  const T = readTilted(svg), p = T.marker(PHONE.key), b = T.marker(BOX.key);
  const apart = p && b && Math.hypot(p.at[0] - b.at[0], p.at[1] - b.at[1]) > 2 * DOT_MU * T.k;
  first.host.dispatchEvent({ type: "click", target: chip, preventDefault() {}, stopPropagation() {} });
  check("open: a tap opens the chip, both drawn round it with their names and lines back; a tap again shuts it",
    openedByTap && T.chips.length === 1 && T.chips[0].say === "Tap to put them back together" && p && b && p.leg && b.leg && apart
    && p.plate && p.plate.text === "Alex's iPhone" && b.plate && b.plate.text.startsWith("MaschineBOX") && !first.state._ovOpenGroups.has(GKEY),
    { openedByTap, chips: T.chips, p: p && { at: p.at, plate: p.plate, leg: p.leg }, b: b && { at: b.at, plate: b.plate, leg: b.leg } });
});

await tryCase("alone: the car far from both: its own dot, name plate and badge, as always", async () => {
  const { svg } = await tilted(OFFICE_OBJS, OFFICE_OBJS.map(o => o.key), OFFICE);
  const car = readTilted(svg).marker(CAR.key);
  check("alone: the car far from both: its own dot, name plate and badge, as always",
    car && car.plate && car.plate.text === "Tesla" && car.badge && !car.leg && !car.leader, car && { at: car.at, plate: car.plate });
});

// ── the owner's living room ─────────────────────────────────────────────────
// His Living Room is about 10 x 9.3 m; his four tags where they were at 20:30 on 12-22 (the trailer's tag and the
// Pixel 0.32 m apart, the robovac 1.7 m from the trailer's, the phone 2.35 m from the Pixel). On his Overview (a
// 1600-pixel window) the robovac and the phone, 3.66 m apart, are 125 pixels apart: 34 pixels a metre, with the
// markers at their designed size (his annotation scale 0.476). A house as spread out as his around it (a garage, a
// wing, a deck), so the map shows a metre in as many of its units as his does.
const LIVING = {
  floors: [{ id: "main", name: "Main", level: 0 }],
  room_geometry_m: { "Living Room": { type: "poly", floor_id: "main", points_m: [[0, -9.3], [10, -9.3], [10, 0], [0, 0]] },
                     Hall: { type: "poly", floor_id: "main", points_m: [[10, -4], [13, -4], [13, 0], [10, 0]] },
                     Garage: { type: "poly", floor_id: "main", points_m: [[13, -9.3], [24, -9.3], [24, 0], [13, 0]] },
                     Wing: { type: "poly", floor_id: "main", points_m: [[0, -20], [12, -20], [12, -9.3], [0, -9.3]] },
                     Deck: { type: "poly", floor_id: "main", points_m: [[-8, -9.3], [0, -9.3], [0, 0], [-8, 0]] } },
  room_meta: { "Living Room": {}, Hall: {}, Garage: {}, Wing: {}, Deck: {} }, room_adjacency: {}, rf_barriers_m: [], light_positions_m: {},
  beacon_positions_m: {}, scanner_positions_m: {}, scanners: {}, map_transforms: {}, floor_elevations: { main: 0 },
};
const tagObj = (key, name, x, y) => ({ key, address: key, kind: "ibeacon", name, user_label: name, identified: true, room: "Living Room",
                                         x_m: x, y_m: y, floor_id: "main", knn_confidence: 0.5, age_s: 1, rssi: -64, sources: [] });
const TAGS = [tagObj("ibeacon:trailer", "Utility Trailer", 6.644, -4.433), tagObj("ibeacon:pixel", "Pixel 8 Pro", 6.329, -4.465),
              tagObj("ibeacon:robovac", "Robovac", 7.111, -6.108), tagObj("ibeacon:phone", "Sam's iPhone", 3.979, -4.21)];
const HIS_PX = 70.71 * 1.7635;     // the robovac to the phone on his Overview, in screen pixels

await tryCase("house: his four tags at his Overview's size: each its own dot and name, the trailer's and the Pixel too", async () => {
  // The width that shows this house as his Overview shows his: the robovac and the phone as far apart on the screen.
  const probe = readTilted((await tilted(TAGS, TAGS.map(o => o.key), LIVING)).svg);
  const vw = Number(probe.vb.split(/\s+/)[2]), dUnits = Math.hypot(...[0, 1].map(i => probe.marker("ibeacon:robovac").at[i] - probe.marker("ibeacon:phone").at[i]));
  const hostW = HIS_PX * vw / dUnits;
  const T = readTilted((await tilted(TAGS, TAGS.map(o => o.key), LIVING, hostW)).svg);
  const usual = hostW / vw > 0.84 && Math.abs(T.k - 0.84 / (hostW / vw)) < 0.002;     // markers at their designed size
  const own = TAGS.map(o => T.marker(o.key));
  const named = own.every((m, i) => m && m.plate && m.plate.text === MG.shortName(TAGS[i].name, m.plate.text.length));
  // The trailer's tag and the Pixel: their dots touch (under the first round's rule, one chip), but by less than half.
  const r = DOT_MU * T.k, d = own[0] && own[1] ? Math.hypot(own[0].at[0] - own[1].at[0], own[0].at[1] - own[1].at[1]) : 0;
  // No name plate on another, nor on any dot.
  const plates = own.map(m => m && m.plate && m.plate.box), dots = own.map(m => m.at).map(a => [a[0] - r, a[1] - r, a[0] + r, a[1] + r]);
  const clear = named && plates.every((p, i) => plates.every((q, j) => j <= i || !hit(p, q))) && plates.every(p => dots.every(b => !hit(p, b)));
  check("house: his four tags at his Overview's size: each its own dot and name, the trailer's and the Pixel too",
    usual && T.chips.length === 0 && named && clear && d > r && d < 2 * r,
    { hostW, k: T.k, d, r, chips: T.chips, own: own.map(m => m && { at: m.at, plate: m.plate }) });
});

await tryCase("size: on a screen two and a half times as wide, all four have their own dot and name", async () => {
  const probe = readTilted((await tilted(TAGS, TAGS.map(o => o.key), LIVING)).svg);
  const vw = Number(probe.vb.split(/\s+/)[2]), dUnits = Math.hypot(...[0, 1].map(i => probe.marker("ibeacon:robovac").at[i] - probe.marker("ibeacon:phone").at[i]));
  const T = readTilted((await tilted(TAGS, TAGS.map(o => o.key), LIVING, 2.5 * HIS_PX * vw / dUnits)).svg);
  const all = TAGS.map(o => T.marker(o.key));
  check("size: on a screen two and a half times as wide, all four have their own dot and name",
    T.chips.length === 0 && all.every((m, i) => m && m.plate && m.plate.text === MG.shortName(TAGS[i].name, m.plate.text.length)),
    { chips: T.chips, all: all.map(m => m && m.plate) });
});

// ── what the map drew last time, and a host that zooms it ──────────────────
// In the Office at 800 pixels, a metre along the drawing is about 43 units and a followed dot's radius about 6.3: the
// phone and a beacon 0.16 m from it are a little more than a radius apart (two dots, but under 1.3 radii: one chip
// that was one); 0.1 m from it, a little less (one chip, but more than half a radius: two dots zoomed in twice).
const NEAR = (dx) => ({ ...BOX, key: "ble:near", address: "ble:near", age_s: 1, x_m: PHONE.x_m + dx, y_m: PHONE.y_m });
const gap = (T, k2) => { const a = T.marker(PHONE.key), b = T.marker(k2); return a && b ? Math.hypot(a.at[0] - b.at[0], a.at[1] - b.at[1]) : null; };
await tryCase("steady: a pair that was one chip on the Tilted map stays one a little apart, with the map's memory", async () => {
  const objs = (dx) => [PHONE, NEAR(dx), CAR], keys = (dx) => objs(dx).map(o => o.key);
  const probe = readTilted((await tilted(objs(0.16), keys(0.16), OFFICE)).svg), r = DOT_MU * probe.k, d = gap(probe, "ble:near");
  const memo = {};
  const first = readTilted((await tilted(objs(0.02), keys(0.02), OFFICE, 800, { _ovMarkMemo: memo })).svg);
  const kept = readTilted((await tilted(objs(0.16), keys(0.16), OFFICE, 800, { _ovMarkMemo: memo })).svg);
  check("steady: a pair that was one chip on the Tilted map stays one a little apart, with the map's memory",
    d > r && d < 1.3 * r && probe.chips.length === 0 && first.chips.length === 1 && kept.chips.length === 1
    && kept.chips[0].key === MG.groupKey([PHONE.key, "ble:near"]), { d, r, probe: probe.chips, first: first.chips, kept: kept.chips });
});

await tryCase("zoomed: in a host that zooms the map itself (Pure Live), the markers are laid out for the size they show at", async () => {
  const objs = [PHONE, NEAR(0.1), CAR], keys = objs.map(o => o.key);
  const one = readTilted((await tilted(objs, keys, OFFICE)).svg), r = DOT_MU * one.k, d = one.chips.length ? null : gap(one, "ble:near");
  const apart = readTilted((await tilted(objs.map(o => (o.key === "ble:near" ? NEAR(1) : o)), keys, OFFICE)).svg);
  const dd = gap(apart, "ble:near") / 10;      // 0.1 m on the map, from 1 m
  const twice = readTilted((await tilted(objs, keys, OFFICE, 800, {}, 2)).svg);
  check("zoomed: in a host that zooms the map itself (Pure Live), the markers are laid out for the size they show at",
    d === null && dd < r && dd > r / 2 && one.chips.length === 1 && twice.chips.length === 0 && !!twice.marker("ble:near") && !!twice.marker(PHONE.key),
    { r, dd, one: one.chips, twice: twice.chips });
});

// ── the Flat map ────────────────────────────────────────────────────────────
// One plan, 1000 x 800, a living room on most of it, five tagged devices in it: the Flat map has no spot for a
// device but its room, and fans them round the room's middle.
const FLAT_MAP = { id: "m1", name: "Main", floor_id: "main", image: { width: 1000, height: 800 },
                   room_bounds: { "Living Room": { type: "poly", points: [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]] } }, receivers: [] };
const FIVE = [...TAGS, tagObj("ibeacon:lidar", "LiDAR iPhone", -0.4, -0.16)];
const FIVE_KEY = MG.groupKey(FIVE.map(o => o.key));

/** The Flat map drawn for real at sx screen pixels across one plan (its zoom z), and its parts; memo: what it drew
 *  last time, when it is handed one. */
function flat(sx, z = 1, open = null, memo = null){
  const { ctx, state, shown } = makeCtx(FIVE, [], { floors: [{ id: "main", name: "Main", level: 0 }] },
    { maps: { list: [FLAT_MAP] }, _2dZoom: z, _2dPanX: 0, _2dPanY: 0, _2dPxBase: { sx, sy: sx * 0.8 }, ...(open ? { _2dOpenGroups: open } : {}),
      ...(memo ? { _2dMarkMemo: memo } : {}) },
    { overview_2d_mode: true });
  const made = [];
  const realCreate = document.createElement;
  document.createElement = (t) => { const n = realCreate(t); made.push(n); return n; };
  try { PV.render2DMap(ctx, { renderRoomGrid: () => el("div"), radios: [], sid: (s) => String(s || "").slice(-3) }); }
  finally { document.createElement = realCreate; }
  const svgDiv = made.find(n => (n.innerHTML || "").includes('data-role="flat-objects"'));
  const svg = svgDiv ? svgDiv.innerHTML : "";
  const layerM = /<g data-role="flat-objects" transform="scale\(([\d.e-]+) ([\d.e-]+)\)">([\s\S]*)<\/g><\/svg>/.exec(svg);
  const layer = layerM ? layerM[3] : "";
  const dev = (key) => {
    const m = new RegExp(`<g data-obj-key="${reEsc(key)}" style="cursor:pointer"[^>]*>([\\s\\S]*?)</g>`).exec(layer);
    if (!m) return null;
    const c = /<circle cx="(-?[\d.]+)" cy="(-?[\d.]+)" r="8"/.exec(m[1]);
    const t = /<text x="(-?[\d.]+)" y="(-?[\d.]+)"[^>]*font-size="13"[^>]*>([^<]*)<\/text>/.exec(m[1]);
    return { dot: c && [+c[1], +c[2]], name: t && { x: +t[1], y: +t[2] - 13 * 0.35, text: unesc(t[3]) }, leg: /stroke-dasharray="3,2"/.test(m[1]) };
  };
  const chips = [...layer.matchAll(/data-group="(\d+)" data-group-key="([^"]+)"[^>]*aria-label="([^"]*)"/g)].map(m => ({ n: +m[1], key: unesc(m[2]), say: unesc(m[3]) }));
  const wrap = svgDiv && svgDiv.parentNode;
  return { svg, layer, scale: layerM ? [+layerM[1], +layerM[2]] : null, dev, chips, svgDiv, wrap, state, shown };
}
// A name's box on the screen (13 px type, as the map sizes it), a dot's.
const nameBox = (n) => { const hw = n.text.length * 13 * 0.3 + 2, hh = 13 * 0.6; return [n.x - hw, n.y - hh, n.x + hw, n.y + hh]; };
const dotBox = (d) => [d[0] - 8, d[1] - 8, d[0] + 8, d[1] + 8];

await tryCase("flat apart: five devices in one room at a desktop size: five dots, five names, none on another", async () => {
  const F = flat(1000);
  const ds = FIVE.map(o => F.dev(o.key));
  const ok = ds.every(d => d && d.dot && d.name) && F.chips.length === 0;
  const clear = ok && ds.every((a, i) => ds.every((b, j) => j <= i || !hit(nameBox(a.name), nameBox(b.name))))
    && ds.every(a => ds.every(b => !hit(nameBox(a.name), dotBox(b.dot))));
  check("flat apart: five devices in one room at a desktop size: five dots, five names, none on another",
    ok && clear && ds.map(d => d.name.text).sort().join() === FIVE.map(o => o.name).sort().join(),
    { chips: F.chips, ds, scale: F.scale });
  // On a phone zoomed out to half (198 pixels across): a step apart, so five dots still, each named (one chip, before).
  const P = flat(396, 0.5), ps = FIVE.map(o => P.dev(o.key));
  check("flat apart: on a phone zoomed out to half, still five dots, each named",
    P.chips.length === 0 && ps.every(d => d && d.dot && d.name), { chips: P.chips });
});

await tryCase("flat chip: on a map so small their dots are on top of each other: one chip naming the first and four more; opened, five round it, named", async () => {
  const shut = flat(240, 0.5), open = flat(240, 0.5, new Set([FIVE_KEY]));
  const ds = FIVE.map(o => open.dev(o.key));
  const round = ds.every(d => d && d.dot && d.name && d.leg)
    && ds.every((a, i) => ds.every((b, j) => j <= i || Math.hypot(a.dot[0] - b.dot[0], a.dot[1] - b.dot[1]) >= 16));
  // The same dot on the screen at any zoom: drawn in pixels (r 8) under one transform into the plan's units.
  const steady = shut.scale && Math.abs(shut.scale[0] - 1 / 120) < 1e-6 && flat(1000).scale && Math.abs(flat(1000).scale[0] - 1 / 1000) < 1e-6;
  const said = unesc((/<text data-group-name="[^"]+"[^>]*>([^<]*)<\/text>/.exec(shut.layer) || [])[1] || "");
  check("flat chip: on a map so small their dots are on top of each other: one chip naming the first and four more; opened, five round it, named",
    shut.chips.length === 1 && shut.chips[0].n === 5 && shut.chips[0].key === FIVE_KEY && FIVE.every(o => !shut.dev(o.key))
    && /5 devices too close to show apart/.test(shut.chips[0].say) && / \+4$/.test(said) && FIVE.some(o => said === o.name + " +4")
    && open.chips.length === 1 && open.chips[0].say === "Tap to put them back together" && round && steady,
    { shut: shut.chips, open: open.chips, said, ds, scale: shut.scale });
});

await tryCase("flat zoom: a wheel zooms the Flat map in; laid out again for the size it shows at, the chip parts into five", async () => {
  const F = flat(240, 0.5);
  // The map on the screen: its svg as wide as the plan's 240 pixels at the zoom it is at; its devices' layer.
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), layer = document.createElementNS(NS, "g");
  svg.getBoundingClientRect = () => { const z = F.state._2dZoom; return { x: 0, y: 0, left: 0, top: 0, width: 240 * z, height: 192 * z, right: 240 * z, bottom: 192 * z }; };
  layer.innerHTML = F.layer;
  const qs = F.svgDiv.querySelector.bind(F.svgDiv);
  F.svgDiv.querySelector = (sel) => (sel === "svg" ? svg : sel === 'g[data-role="flat-objects"]' ? layer : qs(sel));
  await flush();
  const before = (layer.innerHTML.match(/data-group="5"/g) || []).length;
  for (let i = 0; i < 8; i++) F.wrap.dispatchEvent({ type: "wheel", deltaY: -1, clientX: 50, clientY: 50, preventDefault() {} });
  await flush();
  const z = F.state._2dZoom, sx = 240 * z;
  const after = layer.innerHTML, scale = /scale\(([\d.e-]+) ([\d.e-]+)\)/.exec(layer.getAttribute("transform") || "");
  check("flat zoom: a wheel zooms the Flat map in; laid out again for the size it shows at, the chip parts into five",
    before === 1 && z > 1 && !/data-group=/.test(after) && FIVE.every(o => after.includes(`data-obj-key="${o.key}"`))
    && scale && Math.abs(+scale[1] - 1 / sx) < 1e-9 && Math.abs(+scale[2] - 1 / (192 * z)) < 1e-9 && Math.abs(F.state._2dPxBase.sx - 240) < 1e-9,
    { before, z, scale: scale && [scale[1], scale[2]], layer: after.slice(0, 200) });
});

await tryCase("flat zoom: one watch on the map's box lays out each new drawing in it when the box is sized", async () => {
  const seen = [], RO = globalThis.ResizeObserver;
  globalThis.ResizeObserver = class { constructor(fn) { this.fn = fn; seen.push(this); } observe(el) { this.el = el; } disconnect() { this.off = true; } };
  try {
    // 120 pixels across: one chip of five. The map on the screen that wide; its devices' layer as drawn.
    const F = flat(240, 0.5);
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    let w = 120, layer = document.createElementNS(NS, "g");
    svg.getBoundingClientRect = () => ({ x: 0, y: 0, left: 0, top: 0, width: w, height: w * 0.8, right: w, bottom: w * 0.8 });
    layer.innerHTML = F.layer;
    const qs = F.svgDiv.querySelector.bind(F.svgDiv);
    F.svgDiv.querySelector = (sel) => (sel === "svg" ? svg : sel === 'g[data-role="flat-objects"]' ? layer : qs(sel));
    await flush();
    const box = seen.filter(o => o.el === F.svgDiv), before = (layer.innerHTML.match(/data-group="5"/g) || []).length;
    // A new drawing in the box (a filter's button, the radio map arriving: svgDiv.innerHTML = buildSVG(), a new svg),
    // then the window made wider: the box's one watch lays the new drawing's devices out for the width it shows at.
    layer = document.createElementNS(NS, "g");
    layer.innerHTML = F.layer;
    w = 400;
    for (const o of box) o.fn([]);
    const after = layer.innerHTML, scale = /scale\(([\d.e-]+) ([\d.e-]+)\)/.exec(layer.getAttribute("transform") || "");
    check("flat zoom: one watch on the map's box lays out each new drawing in it when the box is sized",
      box.length === 1 && seen.length === 1 && before === 1 && !/data-group=/.test(after) && FIVE.every(o => after.includes(`data-obj-key="${o.key}"`))
      && scale && Math.abs(+scale[1] - 1 / 400) < 1e-9 && F.state._2dMarkMemo.size === 400,
      { observers: seen.map(o => (o.el === F.svgDiv ? "box" : "other")), before, scale: scale && [scale[1], scale[2]], memo: F.state._2dMarkMemo.size });
  } finally { globalThis.ResizeObserver = RO; }
});

await tryCase("flat zoom: what the map drew at one size holds nothing together at another", async () => {
  // 120 pixels across, the five are one chip; 180, five dots. Drawn at 120 first with the map's memory, the 180 one is
  // the same as one with no memory: the memo goes by how wide the map shows (it lays out in screen pixels, px 1 at
  // every size), where it held four of them together.
  const memo = {}, small = flat(120, 1, null, memo), wide = flat(180, 1, null, memo), fresh = flat(180);
  const dots = (F) => FIVE.filter(o => F.dev(o.key) && F.dev(o.key).dot).length;
  check("flat zoom: what the map drew at one size holds nothing together at another",
    small.chips.length === 1 && small.chips[0].n === 5 && wide.chips.length === 0 && fresh.chips.length === 0
    && dots(wide) === 5 && dots(fresh) === 5 && memo.size === 180,
    { small: small.chips, wide: wide.chips, fresh: fresh.chips, size: memo.size });
});

await tryCase("flat tap: a tap opens the chip and shuts it; the drag box holds the pointer only once it moves", async () => {
  const F = flat(396, 0.5);
  const chip = { getAttribute: (a) => (a === "data-group-key" ? FIVE_KEY : null), closest: (sel) => (sel === "[data-group-key]" ? chip : null) };
  F.svgDiv.dispatchEvent({ type: "click", target: chip, preventDefault() {}, stopPropagation() {} });
  const opened = F.state._2dOpenGroups.has(FIVE_KEY);
  F.svgDiv.dispatchEvent({ type: "click", target: chip, preventDefault() {}, stopPropagation() {} });
  const shut = !F.state._2dOpenGroups.has(FIVE_KEY);
  // A device tapped: its details (nothing held the click away from it).
  const dot = { getAttribute: (a) => (a === "data-obj-key" ? "ibeacon:robovac" : null), closest: (sel) => (sel === "[data-obj-key]" ? dot : null) };
  F.svgDiv.dispatchEvent({ type: "click", target: dot, preventDefault() {}, stopPropagation() {} });
  const held = [];
  F.wrap.setPointerCapture = (id) => held.push(id);
  const ev = (type, x, y) => F.wrap.dispatchEvent({ type, button: 0, pointerId: 7, clientX: x, clientY: y, preventDefault() {} });
  ev("pointerdown", 100, 100);
  const onPress = held.length;
  ev("pointermove", 101, 101);
  const onJitter = held.length;
  ev("pointermove", 120, 100);
  check("flat tap: a tap opens the chip and shuts it; the drag box holds the pointer only once it moves",
    opened && shut && F.shown.includes("ibeacon:robovac") && onPress === 0 && onJitter === 0 && held.length === 1 && held[0] === 7,
    { opened, shut, shown: F.shown, onPress, onJitter, held });
  // A mouse pressed on the map and let go where the box never heard it: at its next move no button is down, and the
  // map stays where it is instead of following the mouse.
  const mouse = (type, x, buttons) => F.wrap.dispatchEvent({ type, button: 0, buttons, pointerType: "mouse", pointerId: 8, clientX: x, clientY: 300, preventDefault() {} });
  const from = F.state._2dPanX;
  mouse("pointerdown", 300, 1);
  mouse("pointermove", 340, 1);
  const panned = F.state._2dPanX;
  mouse("pointermove", 420, 0);
  mouse("pointermove", 500, 0);
  check("flat tap: a mouse let go where the box never heard it ends the drag at its next move",
    panned - from === 40 && F.state._2dPanX === panned, { from, panned, after: F.state._2dPanX });
});

// ── the rule itself ─────────────────────────────────────────────────────────
await tryCase("rule: overlapping dots group, a chain is one, apart ones not; a chip takes in a dot its members missed", async () => {
  const dot = (key, x, y) => ({ key, x, y, radius: 6 });
  // More than half on each other: one's middle under the other (5 apart, radius 6); 7 apart, two.
  const chain = MG.groupMarks([dot("a", 0, 0), dot("b", 5, 0), dot("c", 10, 0), dot("d", 100, 0)]);
  const apart = MG.groupMarks([dot("a", 0, 0), dot("b", 7, 0)]);
  // a and b on each other; their chip (radius 12, at x 2) covers c's middle at x 13, which neither dot did (9 from b).
  const grown = MG.groupUntilApart([dot("a", 0, 0), dot("b", 4, 0), dot("c", 13, 0)], (ms) => (ms.length > 1 ? 12 : ms[0].radius));
  const ord = MG.orderMembers([{ key: "z", x: 0, away: true, n: "Z" }, { key: "y", x: 5, away: false, n: "Y" }, { key: "x", x: 1, away: false, n: "X" }],
                              (m) => m.away, (m) => m.n);
  check("rule: overlapping dots group, a chain is one, apart ones not; a chip takes in a dot its members missed",
    chain.length === 2 && chain[0].members.map(m => m.key).join() === "a,b,c" && chain[1].members.map(m => m.key).join() === "d"
    && apart.length === 2 && grown.length === 1 && grown[0].members.length === 3 && ord.map(m => m.key).join() === "x,y,z"
    && MG.shortName("Alex's iPhone", 20) === "Alex's iPhone" && MG.shortName("A very long device name here", 10) === "A very lo…",
    { chain: chain.map(g => g.members.map(m => m.key)), apart: apart.length, grown: grown.map(g => g.members.map(m => m.key)), ord: ord.map(m => m.key) });
});

await tryCase("rule: a name inside the map's edges, and where it stood last time while that is clear", async () => {
  const off = MG.placeNames([{ spots: [[5, 0], [5, 20]], hw: 4, hh: 4 }], [], { bounds: [0, 0, 100, 100] });
  const kept = MG.placeNames([{ spots: [[50, 50], [50, 70]], hw: 4, hh: 4, prefer: 1 }], []);
  const moved = MG.placeNames([{ spots: [[50, 50], [50, 70]], hw: 4, hh: 4, prefer: 1 }], [{ x0: 45, y0: 65, x1: 55, y1: 75 }]);
  check("rule: a name inside the map's edges, and where it stood last time while that is clear",
    off[0].i === 1 && off[0].under === 0 && kept[0].i === 1 && moved[0].i === 0, { off, kept, moved });
});

await tryCase("rule: layoutMarks: names off each other and off every dot; a badge under a dot only where it is clear", async () => {
  const mk = (key, x, y) => ({ key, x, y, r: 6, name: { hw: 30, hh: 7, gap: 2 }, under: { hw: 14, hh: 5, gap: 3 } });
  // Two dots 20 apart side by side: their names would meet over them, so one steps aside; both badges fit.
  const L = MG.layoutMarks([mk("a", 0, 0), mk("b", 20, 0)], { px: 1 });
  const names = L.labels.filter(n => n.kind === "name"), unders = L.labels.filter(n => n.kind === "under");
  const box = (n) => [n.x - n.hw, n.y - n.hh, n.x + n.hw, n.y + n.hh];
  const clear = names.length === 2 && !hit(box(names[0]), box(names[1])) && names.every(n => L.dots.every(d => !hit(box(n), [d.x - 6, d.y - 6, d.x + 6, d.y + 6])));
  // A third dot just under the first: its badge has no clear spot, and is left out rather than drawn over it.
  const M = MG.layoutMarks([mk("a", 0, 0), { key: "c", x: 0, y: 20, r: 6 }], { px: 1 });
  check("rule: layoutMarks: names off each other and off every dot; a badge under a dot only where it is clear",
    L.chips.length === 0 && L.dots.length === 2 && clear && unders.length <= 2 && !M.labels.some(n => n.kind === "under" && n.key === "a"),
    { names: names.map(n => [n.key, n.x, n.y]), unders: unders.map(n => n.key), M: M.labels.map(n => [n.key, n.kind]) });
});

console.log(JSON.stringify({ cases, failures }));
