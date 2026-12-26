// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The regrouped Atlas's words (views/atlas_homes.js) in one language, under the DOM shim on the sidebar's display card
// (lights_map.js), the language loaded from the panel's own files as the Atlas page loads it (lights_panel.js
// I18N_GROUPS through views/i18n.js):
//
//   strings   every word, title and label of the rail, the edge column, each panel (Layers, Scenes with and without
//             scenes, This screen) and Go to ▾'s list (tests/test_atlas_homes_words.py: none left in English)
//   old       the rail layout's card drawn before the regrouped one and after it (its panels opened, its words asked
//             for) is the same, word for word: the regrouped layout's words reach no old control
//
// usage: atlas_homes_words.mjs <www/padspan-ha dir> <en|de|fr|nl>
// prints one JSON line: { lang, strings: [...], failures: [...] }

import { pathToFileURL, fileURLToPath } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2], LANG = process.argv[3] || "en";
if (!WWW) { console.error("usage: atlas_homes_words.mjs <www/padspan-ha dir> <lang>"); process.exit(2); }
install(globalThis);
const kept = new Map();
globalThis.localStorage = { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};
const proto = Object.getPrototypeOf(document.createElement("div"));
const topOf = (n) => { while (n.parentNode) n = n.parentNode; return n; };
Object.defineProperty(proto, "isConnected", { configurable: true, get() { return topOf(this) === document; } });
proto.getRootNode = function () { return topOf(this); };
if (!document.createElementNS) document.createElementNS = (_ns, tag) => document.createElement(tag);
// The language files, read from the panel's own folder as the browser would fetch them.
globalThis.fetch = async (url) => {
  try { const body = readFileSync(fileURLToPath(new URL(String(url))), "utf-8"); return { ok: true, json: async () => JSON.parse(body) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const failures = [];
const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const groups = JSON.parse(/const I18N_GROUPS = (\[.*?\]);/.exec(readFileSync(join(WWW, "lights_panel.js"), "utf-8"))[1]);
const got = await I.useLanguage({ language: LANG }, groups);
if (got !== LANG) failures.push({ name: "language", detail: got });
const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);
await LM.homesModule();

const NOW = Date.UTC(2026, 11, 25, 12);
const S = (state, attributes) => ({ state, attributes, last_changed: new Date(NOW - 3600e3).toISOString(), last_updated: new Date(NOW - 3600e3).toISOString() });
const STATES = {
  "light.kitchen": S("on", { friendly_name: "Kitchen pots", brightness: 200, supported_color_modes: ["brightness"] }),
  "light.office":  S("on", { friendly_name: "Office light", brightness: 120 }),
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
const click = (b) => b && b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {}, composedPath: () => [b] });
const byAttr = (root, name, val) => root._all().filter(n => n.attributes && name in n.attributes && (val === undefined || n.attributes[name] === val));
const settle = async () => { await LM.homesModule(); for (let i = 0; i < 5; i++) await new Promise(r => globalThis._realSetTimeout(r, 5)); };
const newView = () => ({ floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 });
const base = (view, extra) => ({ el, view, floors: MODEL.floors, model: MODEL, byRoom, hiddenEids: new Set(), lightsByEid: byEid, lightsLoading: false,
  tier: "pro", layoutV2: true, displayMode: true, codeChip: true, hitHalo: true, saveView: async () => {}, onHexesBuilt() {},
  screen: { slot: "words", shownAt: 1 }, showcase: true, showcasePresets: [{ name: "Cozy" }], onApplyPreset() {},
  railActions: [{ icon: "📢", word: "Announce", title: "Announce in a room", onclick() {} }],
  house3d: { slot: "words", settings: { atlas_3d_enabled: true }, telemetry() {}, admin: true },
  onClassFilter() {}, classFilter: "all", onHeatmap() {}, heatmap: null, count() {}, toast() {},
  ...extra });
const SCENES = { addons: ["vacation"], wholeHousePresets: [{ name: "Evening", entities: { "light.kitchen": { state: "on" } } }],
  onWholeHouseApply: async () => ({}), onVacationModeEnable: async () => true, onVacationModeDisable: async () => true,
  onVacationOptions: async () => true, presetCall: async () => ({}) };
const HOMES = { layoutHomes: true, homesDoors: { settings() {}, builder() {}, panel() {}, refresh() {} } };

/** A card's words in order: every node's own words, title, label and placeholder (its styles left out). */
const wordsOf = (c) => [c, ...c._all()].filter(n => n.localName !== "style" && !(n.parentNode && n.parentNode.localName === "style"))
  .map(n => [n._text, typeof n.title === "string" ? n.title : "", n.attributes && n.attributes["aria-label"], n.attributes && n.attributes.placeholder]
    .filter(Boolean).join(" | ")).filter(Boolean).join("\n");
const strings = new Set();
// The old layouts' own nodes the panels hold as they are (the whole-house presets' bar, the saved looks' bar, the flat
// map's layout group, Save view and Reset view): built for every layout, never asked for in its words.
const OLD = /(^|\s)(lv-presetbar|lv-ctrlgroup|lv-act|lv-status)(\s|$)/;
const shared = (n, root) => { for (let q = n; q && q !== root.parentNode; q = q.parentNode) if (typeof q.className === "string" && OLD.test(q.className)) return true; return false; };
const take = (root) => {
  if (!root) return;
  for (const n of [root, ...root._all()].filter(x => !shared(x, root))) {
    for (const s of [n._text, typeof n.title === "string" ? n.title : "", n.attributes && n.attributes["aria-label"]]) if (s && /[A-Za-z]/.test(s)) strings.add(String(s).trim());
  }
};
const homesParts = (c) => [...byAttr(c, "data-homes-rail"), ...byAttr(c, "data-homes-edge"), ...byAttr(c, "data-homes-foot"),
  ...byAttr(c, "data-homes-panel"), ...c._all().filter(n => n.className === "lv-homes-menu")];

// The rail layout's card, its rail pressed through, before anything of the regrouped layout ran.
const oldCard = async (warm = false) => {
  for (const k of [...kept.keys()]) kept.delete(k);
  const c = LM.buildLightsMapCard(base(newView(), SCENES));
  document.body.appendChild(c);
  await settle();
  const out = [wordsOf(c)];
  const rail = c._all().find(n => typeof n.className === "string" && n.className.startsWith("lv-rail"));
  // Each button but Live Aboard's (3D does not start under the shim, and a failed start is kept by the page).
  for (const b of rail ? [...rail.children].filter(x => !(x.textContent || "").includes("🏠")) : []) { click(b); out.push(wordsOf(c)); }
  // The first time, ⋯'s list arrives a moment after its press (lights_map.js _loadShowList): waited for, once.
  for (let i = 0; warm && i < 400 && !c._all().some(n => typeof n.className === "string" && /\bla3d-show\b/.test(n.className)); i++)
    await new Promise(r => globalThis._realSetTimeout(r, 25));
  document.body.removeChild(c);
  return out.join("\n");
};
await oldCard(true);                          // once to have every module it fetches in (the ⋯ list's)
const before = await oldCard();

// The regrouped card: every home opened, Go to ▾'s list.
for (const k of [...kept.keys()]) kept.delete(k);
const c = LM.buildLightsMapCard(base(newView(), { ...SCENES, ...HOMES }));
document.body.appendChild(c);
await settle();
if (!byAttr(c, "data-homes-rail").length) failures.push({ name: "regrouped", detail: "no rail" });
for (const p of homesParts(c)) take(p);
for (const home of ["layers", "scenes", "screen"]) {
  click(byAttr(c, "data-home", home)[0]);
  const panel = byAttr(c, "data-homes-panel", home)[0];
  if (!panel) failures.push({ name: "regrouped", detail: `${home} did not open` });
  take(panel);
  click(byAttr(c, "data-home", home)[0]);
}
click(byAttr(c, "data-homes-goto")[0]);
for (const p of homesParts(c)) take(p);
document.body.removeChild(c);
// Scenes with nothing in it: its note.
const c2 = LM.buildLightsMapCard(base(newView(), HOMES));
document.body.appendChild(c2);
await settle();
click(byAttr(c2, "data-home", "scenes")[0]);
take(byAttr(c2, "data-homes-panel", "scenes")[0]);
document.body.removeChild(c2);

const after = await oldCard();
if (before !== after) failures.push({ name: "old", detail: "the rail layout's card differs after the regrouped one drew" });
console.log(JSON.stringify({ lang: LANG, strings: [...strings].sort(), failures }));
process.exit(0);
