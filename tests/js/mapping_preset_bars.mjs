// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The preset bars in Mapping → Atlas builder (views/maps.js's host of the shared bar in lights_map.js), run for real
// under the DOM shim, against a fake server that does what ws_settings.py's preset_save and preset_delete do. Mapping
// keeps its copy of the settings while it is open, so a name another screen saved is not in it:
//
//   replace   Whole house Set on such a name: the server says it exists; the bar stays as it is (the typed name, the
//             armed "Yes, replace it"), and the next tap replaces it; then Mapping's list is the server's
//   look      the same for the look's Save current
//   trimmed   an answer saying the server kept only the first lights of a preset: the bar says so
//
// usage: mapping_preset_bars.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...], sent: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: mapping_preset_bars.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const failures = [], cases = {}, sent = [];
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const sleep = (ms) => new Promise((r) => globalThis._realSetTimeout(r, ms));
const settle = async () => { for (let i = 0; i < 8; i++) await sleep(0); };
const clone = (x) => JSON.parse(JSON.stringify(x));

const MAPS = await import(pathToFileURL(join(WWW, "views", "maps.js")).href);

const rect = (x0, y0, x1, y1) => ({ type: "poly", floor_id: "main", points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }], areas: [],
  room_geometry_m: { Kitchen: rect(0, 0, 5, 4) },
  light_positions_m: { "light.kitchen_pots": { x_m: 2, y_m: 1, floor_id: "main", color: "#fbbf24", shape: "circle", rotation: 0, width_cm: 0, height_cm: 0, margin_cm: 15 } },
  rf_barriers_m: [], scanner_positions_m: {}, beacon_positions_m: {}, map_transforms: {},
};
const S = (eid, state, attrs) => ({ entity_id: eid, state, attributes: { friendly_name: eid, ...attrs }, last_changed: "2026-12-24T10:00:00Z" });
const STATES = {
  "light.kitchen_pots": S("light.kitchen_pots", "on", { brightness: 200 }),
  "light.hall": S("light.hall", "off", {}),
};
const LOOK = { lights_showcase: true, lights_showcase_theme: "hygge" };

function el(tag, attrs = {}, children = []){
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "id") n.id = v;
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

let root = null, renders = 0;
// What the server holds; Mapping's copy (ctx.state.settings) is the one it read when it opened.
let server = null;
function makeCtx(settings){
  server = clone(settings);
  const c = {
    hass: { states: clone(STATES), user: { is_admin: true }, callWS: async () => [], connection: { sendMessagePromise: async () => ({}) } },
    state: { mapsTab: "lights", maps: { list: [] }, model: clone(MODEL), settings: clone(settings), dataMode: "live", _modelLoaded: false },
    helpers: new Proxy({ el, esc: (s) => String(s), pill: (t) => el("span", {}, String(t)), HELP: {} },
      { get: (t, k) => (k in t ? t[k] : () => el("span")) }),
    actions: new Proxy({
      renderRooms: () => { renders++; root = MAPS.render(c); },
      wsCall: async (type, msg) => {
        if (!type.startsWith("padspan_ha/preset_")) return {};
        sent.push([type, clone(msg)]);
        const key = msg.kind === "look" ? "lights_showcase_presets" : "whole_house_presets";
        const list = server[key] || [], there = list.some((x) => x.name === msg.name);
        if (type === "padspan_ha/preset_delete") { server[key] = list.filter((x) => x.name !== msg.name); return { settings: clone(server) }; }
        if (there && !msg.replace) throw { code: "preset_exists", message: "A preset with this name is saved already" };
        const one = msg.kind === "look" ? { name: msg.name, values: msg.values } : { name: msg.name, created_at: 2, entities: msg.entities };
        server[key] = [...list.filter((x) => x.name !== msg.name), one];
        const answer = { settings: clone(server) };
        if (msg.name === "Big") answer.trimmed = { kept: 300, of: 412 };
        return answer;
      },
      modelRefresh: async () => {}, mapsRefreshQuiet: async () => {}, settingsSet: async () => ({}), telemetryEvent: () => {},
    }, { get: (t, k) => (k in t ? t[k] : () => {}) }),
    toast: () => {},
  };
  return c;
}
const all = () => (root ? root._all() : []);
const bar = (label) => all().find((n) => n.classList && n.classList.contains("lv-presetbar") && n.textContent.startsWith(label));
const btn = (b, words) => b && b._all().find((n) => n.localName === "button" && (n.textContent === words || n.textContent.startsWith(words + " (")));
const input = (b) => b && b._all().find((n) => n.localName === "input");
const status = (b) => { const s = b && b._all().find((n) => n.classList && n.classList.contains("lv-status")); return s ? s.textContent : null; };
const press = async (label, words) => { const b = btn(bar(label), words); if (!b) return false; b.click(); await settle(); await sleep(5); await settle(); return true; };
const options = (label) => (bar(label) ? bar(label)._all().filter((n) => n.localName === "option").map((o) => o.getAttribute("value")) : []);

async function open(settings){
  const ctx = makeCtx(settings);
  root = MAPS.render(ctx);
  await settle(); await sleep(20); await settle();
  root = MAPS.render(ctx);
  await settle();
  return ctx;
}

const BASE = { tier: "pro", light_shapes: {}, lights_showcase: true, lights_showcase_presets: [{ name: "Warm", values: LOOK }],
               whole_house_presets: [{ name: "Evening", created_at: 1, entities: { "light.hall": { state: "on" } } }] };

try {
  // Whole house: a name another screen saved after Mapping opened.
  let ctx = await open(BASE);
  server.whole_house_presets.push({ name: "Movie", created_at: 3, entities: { "light.hall": { state: "on" } } });
  const there = !!bar("Whole house");
  input(bar("Whole house")).value = "Movie";
  const before = renders, card = bar("Whole house");
  await press("Whole house", "Set");
  const refused = { sameCard: bar("Whole house") === card, renders: renders - before, name: input(bar("Whole house")).value,
                    asks: !!btn(bar("Whole house"), "Yes, replace it"), status: status(bar("Whole house")),
                    msg: sent[sent.length - 1][1] };
  await press("Whole house", "Yes, replace it");
  const replaced = { replace: sent[sent.length - 1][1].replace, status: status(bar("Whole house")),
                     stored: (server.whole_house_presets.find((x) => x.name === "Movie") || {}).entities,
                     mine: (ctx.state.settings.whole_house_presets || []).map((x) => x.name), listed: options("Whole house").includes("Movie") };
  check("replace: the server says the name exists, the bar stays, the next tap replaces, Mapping's list is the server's",
    there && refused.sameCard && refused.renders === 0 && refused.name === "Movie" && refused.asks
    && refused.status === "A preset with this name is saved already" && refused.msg.replace === false
    && replaced.replace === true && replaced.status.startsWith("Set ✓") && replaced.stored && "light.kitchen_pots" in replaced.stored
    && JSON.stringify(replaced.mine) === JSON.stringify(["Evening", "Movie"]) && replaced.listed,
    { there, refused, replaced });

  // An answer saying the server kept only the first lights of a preset.
  input(bar("Whole house")).value = "Big";
  await press("Whole house", "Set");
  check("trimmed: the bar says the server saved the first lights only",
    status(bar("Whole house")) === "Set ✓ — saved the first 300 of 412 devices", status(bar("Whole house")));

  // The look's Save current: the same.
  ctx = await open(BASE);
  server.lights_showcase_presets.push({ name: "Cool", values: LOOK });
  const look = bar("Presets");
  const lookThere = !!look && !!btn(look, "Save current");
  if (look) input(look).value = "Cool";
  const lb = renders;
  await press("Presets", "Save current");
  const lookRefused = { sameCard: bar("Presets") === look, renders: renders - lb, name: input(bar("Presets")).value,
                        asks: !!btn(bar("Presets"), "Yes, replace it"), status: status(bar("Presets")) };
  await press("Presets", "Yes, replace it");
  const lookReplaced = { replace: sent[sent.length - 1][1].replace, kind: sent[sent.length - 1][1].kind, status: status(bar("Presets")),
                         mine: (ctx.state.settings.lights_showcase_presets || []).map((x) => x.name), listed: options("Presets").includes("Cool") };
  check("look: Save current on a name another screen saved asks, then replaces; Mapping's list is the server's",
    lookThere && lookRefused.sameCard && lookRefused.renders === 0 && lookRefused.name === "Cool" && lookRefused.asks
    && lookRefused.status === "A preset with this name is saved already"
    && lookReplaced.replace === true && lookReplaced.kind === "look" && lookReplaced.status === "Saved ✓"
    && JSON.stringify(lookReplaced.mine) === JSON.stringify(["Warm", "Cool"]) && lookReplaced.listed,
    { lookThere, lookRefused, lookReplaced });
} catch (e) { failures.push({ name: "harness", detail: String(e && e.stack || e).slice(0, 1500) }); }

process.stdout.write(JSON.stringify({ cases, failures, sent: sent.map(([t, m]) => [t, m.name, m.replace]) }) + "\n", () => process.exit(failures.length ? 1 : 0));
