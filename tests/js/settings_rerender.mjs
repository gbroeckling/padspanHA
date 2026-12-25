// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Settings drawn again asks the server nothing (views/settings.js). The panel draws Settings again at every refresh
// and every save; a box that asked the server each time it is drawn sent a websocket call at each of them (Where alarms
// go did, 2026-12-25). A box asks once when it opens, or when the person changes something, and keeps the answer.
// Draws every tab, as an administrator and as anyone else, lets every promise of that draw finish, then draws it again
// with the same page state and prints the calls the second draw sent, per tab.
// The pytest wrapper is tests/test_settings_rerender.py.
//
// Run:  node tests/js/settings_rerender.mjs <repo-root>
import { pathToFileURL } from "node:url";
const ROOT = process.argv[2];
const { install } = await import(pathToFileURL(ROOT + "/tests/js/dom_shim.mjs").href);
install(globalThis);
const SET = await import(pathToFileURL(ROOT + "/custom_components/padspan_ha/www/padspan-ha/views/settings.js").href);

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "id") n.id = v; else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) { if (c == null) continue; if (typeof c === "string" || typeof c === "number") n.appendChild(document.createTextNode(String(c))); else n.appendChild(c); }
  return n;
}
const recorder = () => new Proxy(() => document.createElement("span"), {
  get: (t, k) => k === "then" ? undefined : (k === Symbol.toPrimitive || k === "toString") ? () => "" : recorder() });
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => (globalThis._realSetTimeout || setTimeout)(r, 2)); };

const TABS = ["appearance", "scannermap", "presence", "features", "ai", "atlas", "ui"];

async function twice(tab, admin) {
  const calls = [];
  // A house with one notify target (a box that keeps the list keeps a non-empty one).
  const ask = (type) => { calls.push(type); return Promise.resolve(type === "padspan_ha/notify_services_list" ? { services: ["notify.mobile_app_pixel"] } : {}); };
  const state = {
    dataMode: "live", _dataModeKnown: true, complexity: "advanced", view: "settings", _settingsTab: tab,
    settings: { telemetry_enabled: false, lights_panel_enabled: true, atlas_emergency_button: true, tier: "pro",
      _notices: admin ? { follow: [["notify.mobile_app_pixel", ""]], fallback: [], added: [], waiting: [], labels: {} } : undefined },
    followedAddrs: new Set(), timing: {}, roomTagMap: {},
    model: { floors: [], areas: [], room_meta: {} }, maps: [],
    live: { snapshot: { ble: { radios: [], advertisements: [] }, objects: { list: [], summary: {} } } },
  };
  const helpers = new Proxy({ el, esc: (s) => String(s ?? ""), helpBtn: () => el("button", {}, "?"), radioShortId: () => "",
    isScanner: () => false, roomColor: () => "#fff", pill: (t) => el("span", {}, String(t ?? "")), HELP: {},
    errorText: (e) => String((e && e.message) || e) },
    { get: (t, k) => k in t ? t[k] : recorder() });
  const actions = new Proxy({ renderRooms: () => {}, settingsSet: async () => ({}), canOpen: () => true,
    callWS: async (m) => ask(m && m.type), wsCall: async (type) => ask(type) },
    // Any other action (calibrationGet, followAlertGet...) asks the server too: recorded by its name.
    { get: (t, k) => k in t ? t[k] : (typeof k === "string" ? (...a) => ask(`actions.${k}`) : undefined) });
  const hass = { states: {}, user: { is_admin: admin },
    callWS: async (m) => ask(m && m.type), connection: { sendMessagePromise: async (m) => ask(m && m.type) } };
  const ctx = new Proxy({ hass, state, helpers, actions, toast: () => {} }, { get: (t, k) => k in t ? t[k] : recorder() });
  try { SET.render(ctx); } catch (e) { return { error: String(e && e.message || e) }; }
  await settle();
  const first = calls.length;
  let root;
  try { root = SET.render(ctx); } catch (e) { return { error: String(e && e.message || e) }; }
  await settle();
  const alarms = root._all().find((n) => n.getAttribute && n.getAttribute("data-settings") === "notice-targets");
  return { first: calls.slice(0, first), again: calls.slice(first), alarms: alarms ? alarms.textContent : null };
}

const out = {};
for (const admin of [true, false]) for (const tab of TABS) out[`${admin ? "admin" : "member"}:${tab}`] = await twice(tab, admin);
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
