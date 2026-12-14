// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview's Tilted map, run: one device's marker never hides another's (the owner, 2026-12-14: "One beacon
// should never hide another, put both in the label").
//
//   phone   a followed phone the server placed in the Office, heard now
//   box     a followed beacon placed a few centimetres from it, last heard 18 hours ago (away)
//   car     a followed car placed in the Garage, far from both
//
// The phone and the box become ONE group: one dot with a count, one plate listing both names, the phone (present)
// first and the box marked away; each plate line is its own marker (data-obj-key) for clicks. The car is alone and
// drawn as it always was, with its own plate. Every followed device's name is on the map.
//
// The rule itself (marker_groups.js): touching boxes group (A touches B, B touches C: one group), apart ones don't;
// a group's taller plate pulls in a marker none of its members touched; present before away.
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
const MG = await import(pathToFileURL(join(WWW, "views", "marker_groups.js")).href);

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

// ── the house: an Office and a Garage ───────────────────────────────────────
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }],
  room_geometry_m: { Office: { type: "poly", floor_id: "main", points_m: [[0, 0], [5, 0], [5, 4], [0, 4]] },
                     Garage: { type: "poly", floor_id: "main", points_m: [[8, 0], [14, 0], [14, 6], [8, 6]] } },
  room_meta: { Office: {}, Garage: {} }, room_adjacency: {}, rf_barriers_m: [], light_positions_m: {}, beacon_positions_m: {},
  scanner_positions_m: {}, scanners: {}, map_transforms: {}, floor_elevations: { main: 0 },
};
const PHONE = { key: "irk:aa11", address: "7D:9E:B3:F2:39:94", kind: "private_ble", name: "Nicole's iPhone", user_label: "Nicole's iPhone",
                room: "Office", x_m: 2.5, y_m: 2.0, floor_id: "main", knn_confidence: 0.98, age_s: 1, rssi: -61, sources: [] };
const BOX = { key: "ble:48:87:2D:9D:D1:DB", address: "48:87:2D:9D:D1:DB", kind: "ble", name: "MaschineBOX", user_label: "MaschineBOX",
              room: "", last_room: "Office", x_m: 2.55, y_m: 2.05, floor_id: "main", knn_confidence: 0.69, age_s: 66000, rssi: -91, sources: [] };
const CAR = { key: "ibeacon:1b6295d5:3838:4949", address: "ibeacon:1b6295d5:3838:4949", kind: "ibeacon", name: "Tesla", user_label: "Tesla",
              room: "Garage", x_m: 11, y_m: 3, floor_id: "main", knn_confidence: 0.9, age_s: 2, rssi: -64, sources: [] };
const OBJECTS = [PHONE, BOX, CAR];
const FOLLOWED = new Set(OBJECTS.map(o => o.key));
const AWAY_KINDS = ["ble", "ibeacon", "private_ble"];

const state = {
  view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "advanced",
  timing: {}, buildId: "t", appVersion: "0.0.0-t",
  live: { snapshot: { objects: { list: OBJECTS, summary: { total: OBJECTS.length } }, ble: { radios: [], advertisements: [] }, rooms: [], tags: [], data_mode: "live" } },
  model: MODEL, maps: { list: [] },
  settings: { data_mode: "live", overview_persistent_pins: false, overview_2d_mode: false, hidden_map_ids: [], followed_addrs: [...FOLLOWED] },
  roomTagMap: {}, calibration: { points: [] }, _ctx: {},
};
const helpers = { el, esc, pill: (t) => el("span", {}, String(t ?? "")), HELP: {}, radioShortId: (s) => String(s || "").slice(-5),
  awayTimeoutS: () => 300, isAway: (o, t) => AWAY_KINDS.includes(o.kind) && typeof o.age_s === "number" && o.age_s > t,
  radioName: () => "", scannerStatus: () => "ok", roomColor: () => "#52b788",
  helpBtn: () => el("button", {}, "?"), scannerAddrs: () => new Set(), isScanner: () => false };
const actions = { renderRooms: () => {}, renderNav: () => {}, callWS: async () => ({}), wsCall: async () => ({}),
  calibrationGet: async () => ({ points: [] }), followedHas: (k) => FOLLOWED.has(k), settingsSet: async () => ({}) };
const ctx = new Proxy({
  hass: { states: {}, connection: { sendMessagePromise: async () => ({}) } }, state,
  helpers: new Proxy(helpers, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  actions: new Proxy(actions, { get: (t, k) => (k in t ? t[k] : recorder()) }),
  toast: () => {},
}, { get: (t, k) => (k in t ? t[k] : recorder()) });

const made = [];
const realCreate = document.createElement;
document.createElement = (t) => { const n = realCreate(t); made.push(n); return n; };
let svg = "";
try {
  OV.render(ctx);
  await flush();
  svg = made.map(n => n.innerHTML || "").filter(h => h.includes("<svg") && h.includes("data-obj-key")).pop() || "";
} catch (e) {
  failures.push({ name: "render", detail: String(e && e.stack || e).slice(0, 900) });
} finally {
  document.createElement = realCreate;
}

// ── what the map drew ───────────────────────────────────────────────────────
const objLayer = svg.slice(Math.max(0, svg.indexOf("ISO_OBJECTS_START")));
const groupM = /<g data-obj-key="(grp:[^"]+)" data-group="(\d+)"[^>]*>([\s\S]*?)<\/g><\/g>(?=<g data-obj-key|<line|<g [^d]|$)/.exec(objLayer);
const groupHtml = groupM ? groupM[3] : "";
const texts = [...objLayer.matchAll(/<text[^>]*>([^<]*)<\/text>/g)].map(m => m[1].replace(/&#39;|&apos;/g, "'"));
const lineKeys = [...groupHtml.matchAll(/<g data-obj-key="([^"]+)" data-tip=/g)].map(m => m[1]);
const lineNames = [...groupHtml.matchAll(/<text x="[^"]+" y="[^"]+" fill="[^"]+" font-size="[^"]+" font-weight="700">([^<]*)<\/text>/g)]
  .map(m => m[1].replace(/&#39;|&apos;/g, "'"));
const carAlone = new RegExp(`<g data-obj-key="${CAR.key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}" data-tip=[^>]*data-ann="-?\\d+ -?\\d+"`).test(objLayer);

check("drawn: the map has its object layer", !!svg && objLayer.length > 0, { svgLen: svg.length });
check("group: the phone and the box are ONE group of two", !!groupM && groupM[2] === "2"
      && groupM[1] === MG.groupKey([PHONE.key, BOX.key]), { group: groupM && groupM.slice(1, 3) });
check("plate: one plate lists both names, the present phone first, the box marked away",
      lineNames.length === 2 && lineNames[0] === "Nicole's iPhone" && /^MaschineBOX \(Away\)$/.test(lineNames[1]), { lineNames });
check("lines: each plate line is its own marker for clicks", lineKeys.length === 2 && lineKeys[0] === PHONE.key && lineKeys[1] === BOX.key,
      { lineKeys });
check("alone: the car is drawn on its own, with its own plate", carAlone && texts.includes("Tesla"), { carAlone });
check("never hidden: every followed device's name is on the map",
      ["Nicole's iPhone", "Tesla"].every(n => texts.includes(n)) && texts.some(t => t.startsWith("MaschineBOX")), { texts });

// ── the rule itself ─────────────────────────────────────────────────────────
const B = { l: -10, r: 10, t: -5, b: 5 };
const chain = MG.groupMarks([{ key: "a", x: 0, y: 0, box: B }, { key: "b", x: 15, y: 0, box: B }, { key: "c", x: 30, y: 0, box: B },
                             { key: "d", x: 100, y: 0, box: B }], 1);
check("rule: touching boxes group, a chain is one group, apart ones stay apart",
      chain.length === 2 && chain[0].members.map(m => m.key).join() === "a,b,c" && chain[1].members.map(m => m.key).join() === "d",
      chain.map(g => g.members.map(m => m.key)));
check("rule: k scales the boxes (twice the scale, twice as far reaches)",
      MG.groupMarks([{ key: "a", x: 0, y: 0, box: B }, { key: "b", x: 30, y: 0, box: B }], 1).length === 2
      && MG.groupMarks([{ key: "a", x: 0, y: 0, box: B }, { key: "b", x: 30, y: 0, box: B }], 2).length === 1);
const tall = (ms) => ms.length > 1 ? { l: -10, r: 10, t: -60, b: 5 } : B;
const grown = MG.groupUntilApart([{ key: "a", x: 0, y: 0, box: B }, { key: "b", x: 15, y: 0, box: B }, { key: "c", x: 0, y: -40, box: B }], 1, tall);
check("rule: a group's taller plate pulls in a marker none of its members touched",
      grown.length === 1 && grown[0].members.length === 3, grown.map(g => g.members.map(m => m.key)));
const ord = MG.orderMembers([{ key: "z", x: 0, away: true, n: "Z" }, { key: "y", x: 5, away: false, n: "Y" }, { key: "x", x: 1, away: false, n: "X" }],
                            (m) => m.away, (m) => m.n);
check("rule: present before away, then left to right", ord.map(m => m.key).join() === "x,y,z", ord.map(m => m.key));
check("rule: a long name is cut with an ellipsis, a short one never",
      MG.shortName("Nicole's iPhone", 20) === "Nicole's iPhone" && MG.shortName("A very long device name here", 10) === "A very lo…");

console.log(JSON.stringify({ cases, failures }));
