// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Atlas's map card as each layout draws it with the regrouped arrangement OFF (no host.layoutHomes, or false):
// every node, its classes, attributes, words and drawing, and what the rail and the drawers do when pressed. Run on two
// copies of the panel's files (tests/test_atlas_homes.py: this branch's and the release it started from), the two
// outputs must be the same, character for character: off changes nothing. In a language (de, fr, nl) the panel's words
// are loaded from that copy's own files as the Atlas page loads them (lights_panel.js I18N_GROUPS through views/i18n.js).
//
// usage: atlas_homes_off.mjs <www/padspan-ha dir> [en|de|fr|nl]
// prints one JSON line: { cases: {name: dump} }

import { pathToFileURL, fileURLToPath } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2], LANG = process.argv[3] || "en";
if (!WWW) { console.error("usage: atlas_homes_off.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
const kept = new Map();
globalThis.localStorage = { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};
const proto = Object.getPrototypeOf(document.createElement("div"));
const topOf = (n) => { while (n.parentNode) n = n.parentNode; return n; };
Object.defineProperty(proto, "isConnected", { configurable: true, get() { return topOf(this) === document; } });
proto.getRootNode = function () { return topOf(this); };

if (LANG !== "en") {
  globalThis.fetch = async (url) => {
    try { const body = readFileSync(fileURLToPath(new URL(String(url))), "utf-8"); return { ok: true, json: async () => JSON.parse(body) }; }
    catch (_) { return { ok: false, json: async () => ({}) }; }
  };
  const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
  const groups = JSON.parse(/const I18N_GROUPS = (\[.*?\]);/.exec(readFileSync(join(WWW, "lights_panel.js"), "utf-8"))[1]);
  if (await I.useLanguage({ language: LANG }, groups) !== LANG) { console.error(`${LANG} did not load`); process.exit(3); }
}
const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);

const NOW = Date.UTC(2026, 11, 25, 12);
const S = (state, attributes) => ({ state, attributes, last_changed: new Date(NOW - 3600e3).toISOString(), last_updated: new Date(NOW - 3600e3).toISOString() });
const STATES = {
  "light.kitchen": S("on", { friendly_name: "Kitchen pots", brightness: 200, supported_color_modes: ["brightness"] }),
  "light.office":  S("off", { friendly_name: "Office light" }),
  "binary_sensor.hall_motion": S("on", { friendly_name: "Hall motion", device_class: "motion" }),
  "sensor.kitchen_temp": S("21.5", { friendly_name: "Kitchen temperature", device_class: "temperature", unit_of_measurement: "°C" }),
};
const AREAS = { "light.kitchen": "Kitchen", "light.office": "Office", "binary_sensor.hall_motion": "Kitchen", "sensor.kitchen_temp": "Kitchen" };
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }],
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Office: rect("upper", 0, 0, 10, 8) },
  light_positions_m: { "light.kitchen": { x_m: 3, y_m: 2, floor_id: "main" }, "light.office": { x_m: 5, y_m: 4, floor_id: "upper" },
                       "binary_sensor.hall_motion": { x_m: 1, y_m: 1, floor_id: "main" }, "sensor.kitchen_temp": { x_m: 2, y_m: 2, floor_id: "main" } },
};
const all = LM.gatherLights(STATES, AREAS, undefined, "pro", undefined, undefined, undefined, undefined, NOW);
const byEid = Object.fromEntries(all.map(l => [l.entity_id, l])), byRoom = {};
for (const l of all) (byRoom[l.area_name] = byRoom[l.area_name] || []).push(l);
function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
/** A node as text: its tag, classes, attributes (sorted), its own words, its drawing, its children. */
function dump(n){
  if (!n || typeof n !== "object") return String(n);
  const attrs = Object.keys(n.attributes || {}).sort().map(k => `${k}=${n.attributes[k]}`).join(" ");
  const kids = (n.children || []).map(dump).join("");
  return `<${n.localName}${n.className ? " ." + n.className : ""}${attrs ? " " + attrs : ""}${n._text ? " «" + n._text + "»" : ""}${n._html ? " html:" + n._html.length + ":" + hash(n._html) : ""}>${kids}</>`;
}
function hash(s){ let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return h; }
const click = (b) => b && b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {}, composedPath: () => [b] });
const base = (view, extra) => ({ el, view, floors: MODEL.floors, model: MODEL, byRoom, hiddenEids: new Set(), lightsByEid: byEid, lightsLoading: false,
  tier: "pro", codeChip: true, hitHalo: true, saveView: async () => {}, onHexesBuilt() {},
  screen: { slot: "off", shownAt: 1 }, showcase: true, showcasePresets: [{ name: "Cozy" }], onApplyPreset() {},
  railActions: [{ icon: "📢", word: "Announce", title: "Announce in a room", onclick() {} }],
  house3d: { slot: "off", settings: { atlas_3d_enabled: true }, telemetry() {} },
  onClassFilter() {}, classFilter: "all", onHeatmap() {}, heatmap: null, count() {}, toast() {},
  addons: ["vacation"], wholeHousePresets: [{ name: "Evening", entities: { "light.kitchen": { state: "on" } } }],
  onWholeHouseApply: async () => ({}), onVacationModeEnable: async () => true, onVacationOptions: async () => true, presetCall: async () => ({}),
  ...extra });
const LAYOUTS = {
  rail: { layoutV2: true, displayMode: true },
  rail_homes_false: { layoutV2: true, displayMode: true, layoutHomes: false },
  classic: { layoutV2: false, displayMode: true },
  wall: { layoutV2: true, displayMode: true, wall: true },
  builder: { layoutV2: true, displayMode: false, onLayoutV2() {}, screen: null },
  filtered: { layoutV2: true, displayMode: true, classFilter: "motion" },
};
const cases = {};
for (const [name, extra] of Object.entries(LAYOUTS)) {
  for (const k of [...kept.keys()]) kept.delete(k);
  const view = { floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 };
  const c = LM.buildLightsMapCard(base(view, extra));
  document.body.appendChild(c);
  const out = [dump(c)];
  // Each rail button pressed in turn, and the view's words after each (its drawers, its hidden state).
  const rail = c._all().find(n => typeof n.className === "string" && n.className.startsWith("lv-rail"));
  for (const b of rail ? [...rail.children] : []) {
    click(b);
    out.push(JSON.stringify({ drawer: view.drawer || null, railHidden: !!view.railHidden, homes: view.homes === undefined ? "unset" : view.homes }));
  }
  document.body.removeChild(c);
  cases[name] = out.join("\n");
}
console.log(JSON.stringify({ cases }));
process.exit(0);
