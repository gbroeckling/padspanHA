// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The regrouped Atlas's own file (views/atlas_homes.js) as a page loads it, in a process of its own (the module is
// asked for once a page load, so each case needs a fresh one):
//
//   ready   the sidebar's kept card (keepCard) drawn before the file is in: the first render after it arrives
//           (homesReady) draws the arrangement's controls, never waiting for the next poll
//   fail    the file refused: the rail layout's controls at once (never a card without controls), said once and
//           counted; asked for again by itself after a wait (the 3D code's heal: _laHealDue), under a new address
//           (&retry=n), and then the arrangement's controls
//
// usage: atlas_homes_load.mjs <www/padspan-ha dir> ready|fail
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { registerHooks } from "node:module";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2], CASE = process.argv[3];
if (!WWW || !CASE) { console.error("usage: atlas_homes_load.mjs <www/padspan-ha dir> ready|fail"); process.exit(2); }
// "fail": the file's first address is refused (as a dropped download), any address with &retry=n loads.
const asked = [];
registerHooks({
  load(url, context, next) {
    if (/\/atlas_homes\.js(\?|$)/.test(url)) {
      asked.push(url);
      if (CASE === "fail" && !/[?&]retry=\d+/.test(url)) throw new Error("PadSpan test: the download was refused");
    }
    return next(url, context);
  },
});
install(globalThis);
const kept = new Map();
globalThis.localStorage = { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };
const proto = Object.getPrototypeOf(document.createElement("div"));
const topOf = (n) => { while (n.parentNode) n = n.parentNode; return n; };
Object.defineProperty(proto, "isConnected", { configurable: true, get() { return topOf(this) === document; } });
proto.getRootNode = function () { return topOf(this); };
const realNow = Date.now;
let skew = 0;
Date.now = () => realNow() + skew;

const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);
const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

const NOW = Date.UTC(2026, 11, 25, 12);
const S = (state, attributes) => ({ state, attributes, last_changed: new Date(NOW - 3600e3).toISOString(), last_updated: new Date(NOW - 3600e3).toISOString() });
const STATES = { "light.kitchen": S("on", { friendly_name: "Kitchen pots", brightness: 200 }), "light.office": S("off", { friendly_name: "Office light" }) };
const AREAS = { "light.kitchen": "Kitchen", "light.office": "Office" };
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }],
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Office: rect("upper", 0, 0, 10, 8) },
  light_positions_m: { "light.kitchen": { x_m: 3, y_m: 2, floor_id: "main" }, "light.office": { x_m: 5, y_m: 4, floor_id: "upper" } },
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
// The sidebar as lights_panel.js has it: one kept card, drawn again by each render (a poll, homesReady).
const view = { floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 }, keep = {}, said = [], counted = [];
let card = null;
const host = () => ({ el, view, floors: MODEL.floors, model: MODEL, byRoom, hiddenEids: new Set(), lightsByEid: byEid, lightsLoading: false,
  tier: "pro", layoutV2: true, displayMode: true, codeChip: true, hitHalo: true, saveView: async () => {}, onHexesBuilt() {},
  screen: { slot: "load", shownAt: 1 }, keepCard: keep, layoutHomes: true, homesReady: () => render(),
  railActions: [{ icon: "📢", word: "Announce", title: "Announce in a room", onclick() {} }],
  house3d: { slot: "load", settings: {}, telemetry: (n) => counted.push(n) },
  onClassFilter() {}, classFilter: "all", count: (n) => counted.push(n), toast: (m) => said.push(m) });
function render(){
  const c = LM.buildLightsMapCard(host());
  if (c !== card) { if (card && card.parentNode) card.parentNode.removeChild(card); document.body.appendChild(c); card = c; }
  return c;
}
const has = (attr) => card._all().some(n => n.attributes && attr in n.attributes);
const railBtns = () => card._all().filter(n => n.className === "lv-railbtn" || (typeof n.className === "string" && /\blv-railbtn\b/.test(n.className)));
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise(r => globalThis._realSetTimeout(r, 2)); };

if (CASE === "ready") {
  render();
  // Before the file is in: the page is never without controls (the rail layout's), and not yet the arrangement's.
  check("ready", railBtns().length >= 3 && !has("data-homes-rail"), { rail: railBtns().length });
  await settle();
  check("ready", has("data-homes-rail") && has("data-homes-edge"), "the arrangement's controls the moment its file is in");
  check("ready", !card._all().some(n => n.attributes && n.attributes["data-la3d-switch"] !== undefined), "the rail layout's own buttons gone");
} else {
  render();
  await settle();
  // The file refused: the rail layout's controls at once, said once, counted once.
  check("fail", railBtns().length >= 3 && !has("data-homes-rail"), { rail: railBtns().length });
  check("fail", said.length === 1, said);
  check("fail", counted.filter(n => n === "atlas_homes_fallback:load").length === 1, counted);
  render(); render();
  await settle();
  check("fail", said.length === 1 && counted.filter(n => n === "atlas_homes_fallback:load").length === 1, "said and counted once, however many renders");
  // A poll before the wait is over asks nothing again; one after it asks under a new address, and the arrangement comes.
  const before = asked.length;
  skew = 20000; render(); await settle();
  check("fail", asked.length === before, { asked });
  skew = 40000; render(); await settle();
  check("fail", asked.length === before + 1 && /[?&]retry=1\b/.test(asked[asked.length - 1]), { asked });
  check("fail", has("data-homes-rail") && has("data-homes-edge"), "the arrangement once its file came");
  check("fail", counted.includes("atlas_homes_retry:load:ok"), counted);
}
await flush(4);
console.log(JSON.stringify({ cases, failures }));
process.exit(0);
