// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// RUN Settings → Atlas's leak sensor lists (views/settings.js, issue #112 and its review).
//
// The sensors left out, each with the server's reason (settings_get's
// flood_latches {not_counted}): one marked "Not a leak sensor" with Count it
// again, one left out by itself with Count it as a leak sensor; then the ones
// counted by choice with Back to automatic. Each button sends one choice
// (leak_sensor_choice), never a list; someone who is not an administrator
// sees the lists without buttons.
//
// usage: leak_settings.mjs <views-dir>
// prints one JSON line: { rows, sent, userButtons, failures }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const VIEWS = process.argv[2];
if (!VIEWS) { console.error("usage: leak_settings.mjs <views-dir>"); process.exit(2); }
install(globalThis);

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const noop = () => el("span");
const failures = [];
const sent = [];
const S = await import(pathToFileURL(join(VIEWS, "settings.js")).href);
const names = { "binary_sensor.wc": "WC soil", "binary_sensor.atlas_rain": "Roof rain", "binary_sensor.is_raining": "Is Raining",
                "binary_sensor.deck": "Deck puddle", "binary_sensor.shed": "Shed leak" };
const ctxFor = (admin) => ({
  hass: { user: { is_admin: admin },
          states: Object.fromEntries(Object.entries(names).map(([eid, n]) => [eid, { state: "off", attributes: { friendly_name: n } }])) },
  state: { view: "settings", complexity: "advanced", _settingsTab: "atlas", model: { floors: [], areas: [] },
    settings: { lights_panel_enabled: true, advanced_extra_tabs: [],
      leak_not_sensors: ["binary_sensor.wc", "binary_sensor.gone"], leak_count_anyway: ["binary_sensor.shed"],
      flood_latches: { "binary_sensor.wc": { not_counted: "not_sensor" }, "binary_sensor.atlas_rain": { not_counted: "rain_entity" },
                       "binary_sensor.is_raining": { triggered_at: 1, expires_at: 2, not_counted: "weather_platform" },
                       "binary_sensor.deck": { not_counted: "outdoor" }, "binary_sensor.kitchen": { triggered_at: 1, expires_at: 2 } } } },
  helpers: new Proxy({ el, esc: (s) => String(s), roomColor: () => "#52b788", helpBtn: noop, errorText: (e) => String(e) },
    { get: (t, k) => (k in t ? t[k] : noop) }),
  actions: new Proxy({ wsCall: async (type, data = {}) => { if (type === "padspan_ha/settings_set") sent.push(data); return {}; },
    renderRooms() {}, renderNav() {} }, { get: (t, k) => (k in t ? t[k] : () => {}) }),
  toast() {},
});

const out = { rows: null, sent, userButtons: null, failures };
try {
  const rowsOf = (root) => root._all().filter(n => n.getAttribute && n.getAttribute("data-leak-sensor"));
  const admin = rowsOf(S.render(ctxFor(true)));
  out.rows = admin.map(r => [r.getAttribute("data-leak-sensor"), r.getAttribute("data-leak-why"), r.textContent]);
  for (const r of admin) {
    const b = r._all().find(n => n.localName === "button");
    if (b) b.click();
  }
  await flush();
  out.userButtons = rowsOf(S.render(ctxFor(false))).map(r => r._all().filter(n => n.localName === "button").length);
} catch (e) {
  failures.push(String(e && e.stack || e));
}
console.log(JSON.stringify(out));
