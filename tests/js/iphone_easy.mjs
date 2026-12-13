// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// An iPhone tracked without outside help (2026-12-13), run for real on the shipped views:
//   row:      an iPhone's row on the Overview (Basic and Advanced) never gets the Android steps, its Setup opens the
//             key reader's steps already named and given to its person, and a linked key shows it done with its room
//   save:     a key saved from a row, or from the IRK Manager's Add & validate, is named and given to its person
//   manager:  the IRK Manager draws the key reader's steps for an iPhone row, whatever its switches say
//   config:   the key reader's ready-made config in Bluetooth → ESPHome Configs
//   lidar:    the room-scan walk-through says up front which of this person's phones can scan
//
// Run: node tests/js/iphone_easy.mjs <repo root>
// Prints one JSON line: { cases: {name: bool}, failures: [...] }.
import { pathToFileURL } from "node:url";

const ROOT = process.argv[2];
const { install } = await import(pathToFileURL(ROOT + "/tests/js/dom_shim.mjs").href);
install(globalThis);
const VIEWS = ROOT + "/custom_components/padspan_ha/www/padspan-ha/views/";
const IP = await import(pathToFileURL(VIEWS + "iphone_irk.js").href);
const OV = await import(pathToFileURL(VIEWS + "overview.js").href);
const BT = await import(pathToFileURL(VIEWS + "bluetooth.js").href);
const RP = await import(pathToFileURL(VIEWS + "rough_plan.js").href);

const cases = {}, failures = [];
const check = (name, ok, info) => { cases[name] = !!ok; if (!ok) failures.push({ name, info }); };
const wait = () => new Promise(r => (globalThis._realSetTimeout || setTimeout)(r, 5));

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) { if (c == null) continue; n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c); }
  return n;
}
const quiet = () => new Proxy(() => document.createElement("span"), { get: (t, k) => k === "then" ? undefined : quiet() });
const find = (root, pred) => { let hit = null; (function walk(n) { if (hit || !n) return; if (pred(n)) { hit = n; return; } for (const c of n.children || []) walk(c); })(root); return hit; };
const all = (root, pred) => { const out = []; (function walk(n) { if (!n) return; if (pred(n)) out.push(n); for (const c of n.children || []) walk(c); })(root); return out; };
const attr = (n, k) => n && n.getAttribute && n.getAttribute(k);

const KEY = "irk:00112233445566778899aabbccddeeff";
const PEOPLE = { "person.sam": { attributes: { friendly_name: "Sam" } }, "person.alex": { attributes: { friendly_name: "Alex" } } };
const PHONES = [
  { entity_id: "", device_name: "Pixel", model: "Pixel 8", manufacturer: "Google", state: "sensor_not_registered", attributes: {}, person: "" },
  { entity_id: "", device_name: "Sam's iPhone", model: "iPhone18,3", manufacturer: "Apple", state: "sensor_not_registered", attributes: {}, person: "person.sam", key_via: "" },
  { entity_id: "", device_name: "Alex's iPhone", model: "iPhone16,1", manufacturer: "Apple", state: "sensor_not_registered", attributes: {},
    person: "person.alex", has_irk: true, irk_canonical: KEY, key_via: "person" },
];

function makeCtx(over = {}) {
  const calls = [], events = [];
  const state = { view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "basic", settings: {}, maps: { list: [] }, model: {},
    followedAddrs: new Set(),
    live: { snapshot: { source: "live", rooms: [], ble: { radios: [], advertisements: [], diag: { ok: true, errors: [] } },
      objects: { list: [{ address: KEY, room: "Kitchen" }], summary: {} } } }, ...over };
  const helpers = new Proxy({ el, esc: s => String(s ?? ""), helpBtn: () => el("button", {}, "?"), radioShortId: s => String(s || ""),
    roomColor: () => "#fff", isAway: () => false, awayTimeoutS: () => 120, scannerAddrs: () => new Set(), isScanner: () => false,
    scannerStatus: () => "ok", mapImageUrl: () => "", errorText: e => String(e && e.message || e) }, { get: (t, k) => k in t ? t[k] : quiet() });
  const actions = new Proxy({ renderRooms: () => {}, callWS: async () => ({}), showView: (v) => { state.view = v; }, renderNav: () => {},
    telemetryEvent: (n) => events.push(n), followedHas: () => false,
    wsCall: async (type, msg) => {
      calls.push([type, msg]);
      if (type === "padspan_ha/companion_discover") return { phones: PHONES };
      if (type === "padspan_ha/irk_add") return { ok: true, canonical_id: "irk:ffeeddccbbaa99887766554433221100", verified: true, matched_count: 1 };
      if (type === "padspan_ha/settings_set") return { settings: { atlas_3d_carries: msg.atlas_3d_carries } };
      return {};
    } }, { get: (t, k) => k in t ? t[k] : quiet() });
  return { ctx: { hass: { states: PEOPLE, user: { is_admin: true } }, state, helpers, actions, toast: () => {} }, calls, events };
}

// ── row: the Overview's iPhone rows, both cards, with the iPhone setting off ──────────────────────────────────────
for (const mode of ["basic", "advanced"]) {
  const { ctx, calls, events } = makeCtx({ complexity: mode });
  const root = OV.render(ctx);
  for (let i = 0; i < 12; i++) await wait();
  const rowOf = (name) => { const n = find(root, x => x.children && x.children[0] && x.children[0].children && x.children[0].children[0] && x.children[0].children[0].textContent === name); return n; };
  const sam = rowOf("Sam's iPhone"), alex = rowOf("Alex's iPhone"), pixel = rowOf("Pixel");
  check(`row: ${mode}: the three phones are drawn`, !!sam && !!alex && !!pixel);
  check(`row: ${mode}: an iPhone is never told about BLE Transmitter`, sam && !/Transmitter/i.test(sam.textContent) && !/already tracked via iBeacon/.test(sam.textContent), sam && sam.textContent);
  check(`row: ${mode}: an Android phone still is`, pixel && /BLE Transmitter sensor not enabled/.test(pixel.textContent), pixel && pixel.textContent);
  const setup = find(sam, n => attr(n, "data-phone-key") === "setup");
  check(`row: ${mode}: the iPhone's Setup`, !!setup && setup.textContent === "Setup");
  const done = find(alex, n => attr(n, "data-phone-key") === "done");
  check(`row: ${mode}: a linked key shows it done, with its room`, !!done && /Tracked by its key/.test(done.textContent) && /Tracked by its key · in Kitchen/.test(alex.textContent), alex && alex.textContent);
  check(`row: ${mode}: done is counted once a page`, events.filter(e => e === "phone_key_row_done").length <= 1);
  // Setup opens the key reader's steps, named and given to its person.
  globalThis.alert = () => { throw new Error("an alert"); };
  setup.click();
  const S = ctx.state._irkCapture || {};
  check(`row: ${mode}: Setup fills in its name and person`, S.name === "Sam's iPhone" && S.person === "person.sam" && S.kind === "iphone", S);
  check(`row: ${mode}: Setup opens the IRK Manager`, ctx.state.view === "bluetooth" && ctx.state.btTab === "irk_panel" && ctx.state._iphoneSetup === true);
  check(`row: ${mode}: Basic shows only the steps, Advanced the tab`, mode === "basic"
    ? (ctx.state._focus && ctx.state._focus.part === "iphone_capture" && /Sam's iPhone/.test(ctx.state._focus.title))
    : ctx.state._focus === null || ctx.state._focus === undefined, ctx.state._focus);
  check(`row: ${mode}: Setup is counted`, events.includes("phone_key_row_setup"), events);
  // The help under Add IRK: an iPhone's own, an Android phone's with the menu that exists.
  const helps = all(root, n => n.localName === "div" && /IRK is optional|followed by its key alone/.test(n.textContent || "") && !(n.children || []).length);
  check(`row: ${mode}: each row's own help`, helps.some(n => /followed by its key alone/.test(n.textContent)) &&
    helps.some(n => /Settings → Tracking → Phones and guest tags → Phone Tracking \(Private BLE\)/.test(n.textContent)), helps.map(n => n.textContent));

  // save: a key typed on Sam's row is named and given to Sam.
  const fields = find(sam, n => attr(n, "data-key-fields") === "");
  const nameInp = fields && find(fields, n => attr(n, "data-key-field") === "name");
  const personSel = fields && find(fields, n => attr(n, "data-key-field") === "person");
  check(`save: ${mode}: the row asks its name and whose it is, filled in`, !!nameInp && nameInp.value === "Sam's iPhone" && personSel && personSel.value === "person.sam");
  const inputs = all(sam, n => n.localName === "input" && /Paste IRK/.test(n.placeholder || attr(n, "placeholder") || ""));
  const saveBtn = find(sam, n => n.localName === "button" && n.textContent === "Save");
  if (inputs[0] && saveBtn) {
    nameInp.value = "Sam's phone";
    inputs[0].value = "ffeeddccbbaa99887766554433221100";
    saveBtn.click();
    for (let i = 0; i < 8; i++) await wait();
  }
  const add = calls.find(c => c[0] === "padspan_ha/irk_add");
  const label = calls.find(c => c[0] === "padspan_ha/object_label_set");
  const carry = calls.find(c => c[0] === "padspan_ha/settings_set");
  check(`save: ${mode}: saved under the name typed`, add && add[1].name === "Sam's phone", add);
  check(`save: ${mode}: labelled and given to its person`, label && label[1].label === "Sam's phone" && label[1].address === "irk:ffeeddccbbaa99887766554433221100"
    && carry && (carry[1].atlas_3d_carries["person.sam"] || []).includes("irk:ffeeddccbbaa99887766554433221100"), [label, carry]);
  check(`save: ${mode}: counted where, and with a person`, events.includes("phone_key_saved_overview") && events.includes("phone_key_person"), events);
}

// ── manager: the IRK Manager after an iPhone row's Setup, both switches off ──────────────────────────────────────
{
  const { ctx } = makeCtx({ view: "bluetooth", btTab: "irk_panel", complexity: "advanced",
    _irkPanelStatus: { devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: false } });
  const before = BT.render(ctx);
  check("manager: without the Setup, no wizard as before", !find(before, n => attr(n, "data-focus-part") === "iphone_capture"));
  check("manager: no entries is not called not installed", /No Private BLE Device entries in Home Assistant/.test(before.textContent) && !/not installed/.test(before.textContent));
  ctx.state._iphoneSetup = true;
  ctx.state._irkCapture = { name: "Sam's iPhone", person: "person.sam", kind: "iphone", found: null, devices: [], done: "" };
  const after = BT.render(ctx);
  const steps = find(after, n => attr(n, "data-focus-part") === "iphone_capture");
  check("manager: the key reader's steps are drawn", !!steps && /Heart Sensor/.test(steps.textContent) && /IRK Capture/.test(steps.textContent) && !/Other Devices/.test(steps.textContent));
  const nm = steps && find(steps, n => attr(n, "data-capture") === "name"), pp = steps && find(steps, n => attr(n, "data-capture") === "person");
  check("manager: named and given to its person already", nm && nm.value === "Sam's iPhone" && pp && pp.value === "person.sam");
  const link = find(after, n => n.localName === "a" && attr(n, "href") === "https://github.com/DerekSeaman/irk-capture");
  check("manager: irk-capture is a link", !!link);
  // Basic: only the steps, under the bar back.
  ctx.state.complexity = "basic";
  ctx.state._focus = { view: "bluetooth", tab: "irk_panel", part: "iphone_capture", title: "Track Sam's iPhone", back: { view: "overview", label: "Overview" } };
  const basic = BT.render(ctx);
  check("manager: Basic shows only the steps", !!find(basic, n => attr(n, "data-focus-part") === "iphone_capture") && !/Registered IRK devices/.test(basic.textContent));
}

// ── save: the IRK Manager's Add & validate asks the name and whose it is ─────────────────────────────────────────
{
  const { ctx, calls, events } = makeCtx({ view: "bluetooth", btTab: "irk_panel", complexity: "advanced",
    _irkPanelStatus: { devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: true } });
  const root = BT.render(ctx);
  const person = find(root, n => attr(n, "data-irk-add") === "person");
  const irk = find(root, n => n.localName === "input" && /IRK \(hex, base64 or colon-separated\)/.test(attr(n, "placeholder") || ""));
  const name = find(root, n => n.localName === "input" && /Device name/.test(attr(n, "placeholder") || ""));
  const addBtn = find(root, n => n.localName === "button" && n.textContent === "Add & validate");
  check("save: manager: the add form has whose it is", !!person && person.children.length === 3);
  irk.value = "ffeeddccbbaa99887766554433221100";
  addBtn.click(); for (let i = 0; i < 4; i++) await wait();
  check("save: manager: no name, nothing saved", !calls.some(c => c[0] === "padspan_ha/irk_add"));
  name.value = "Alex's watch"; person.value = "person.alex";
  addBtn.click(); for (let i = 0; i < 8; i++) await wait();
  const carry = calls.find(c => c[0] === "padspan_ha/settings_set");
  check("save: manager: saved, labelled and given to its person", calls.some(c => c[0] === "padspan_ha/irk_add" && c[1].name === "Alex's watch")
    && calls.some(c => c[0] === "padspan_ha/object_label_set" && c[1].label === "Alex's watch")
    && carry && (carry[1].atlas_3d_carries["person.alex"] || []).length === 1, calls);
  check("save: manager: counted", events.includes("phone_key_saved_manager"));
}

// ── config: the key reader in Bluetooth → ESPHome Configs ─────────────────────────────────────────────────────────
{
  const { ctx } = makeCtx({ view: "bluetooth", btTab: "esphome_configs", complexity: "advanced" });
  const root = BT.render(ctx);
  const pre = all(root, n => n.localName === "pre").map(n => n.textContent).find(t => /irk-capture/.test(t)) || "";
  check("config: the key reader's YAML is there", !!pre);
  check("config: pinned to v1.7.12 in both places", (pre.match(/v1\.7\.12/g) || []).length >= 3 && /ref: v1\.7\.12/.test(pre) && /irk_component_ref: v1\.7\.12/.test(pre));
  check("config: ESP-IDF and its minimum ESPHome", /type: esp-idf/.test(pre) && /min_version: 2026\.9\.0/.test(pre));
  check("config: secrets as placeholders", /key: !secret api_key/.test(pre) && /ssid: !secret wifi_ssid/.test(pre) && /password: !secret ota_password/.test(pre));
  check("config: nothing else runs Bluetooth", !/^\s*(esp32_ble_tracker|bluetooth_proxy|esp32_improv|esp32_ble):/m.test(pre), pre);
  check("config: credited and linked", /Derek Seaman/.test(pre) && /MIT/.test(pre) && !!find(root, n => attr(n, "data-esphome-config-link") === "irk_capture"));
  check("config: its notes", /Bluetooth proxy at the same time/.test(root.textContent) && /Heart Sensor/.test(root.textContent) && /“IRK Capture”/.test(root.textContent));
}

// ── lidar: the walk-through's first screen ────────────────────────────────────────────────────────────────────────
{
  const L = RP.lidarLines;
  const no = L([{ name: "Sam's iPhone", model: "iPhone18,3", model_name: "iPhone 17", lidar: false }]);
  check("lidar: no LiDAR said plainly, with the model", no.none && no.anyNo && /Sam's iPhone \(iPhone 17\) has no LiDAR/.test(no.lines[0]), no);
  const yes = L([{ name: "Sam's iPhone", model: "iPhone16,1", model_name: "iPhone 15 Pro", lidar: true }]);
  check("lidar: one with LiDAR", !yes.none && !yes.anyNo && /has LiDAR/.test(yes.lines[0]));
  const unknown = L([{ name: "Sam's iPhone", model: "iPhone19,1", model_name: "", lidar: null }]);
  check("lidar: unknown says nothing", !unknown.none && !unknown.anyNo && unknown.lines.length === 0);
  const several = L([{ name: "iPad", model: "iPad16,3", model_name: "iPad Pro (2024)", lidar: true }, { name: "Sam's iPhone", model: "iPhone18,3", model_name: "iPhone 17", lidar: false }]);
  check("lidar: several, each said", !several.none && several.anyNo && several.lines.length === 2);
  check("lidar: one unknown beside one without keeps the question", !L([{ lidar: false, name: "a", model: "iPhone18,3" }, { lidar: null, name: "b", model: "iPhone19,1" }]).none);
  const draw = async (devices) => {
    const { ctx, calls, events } = makeCtx({ view: "maps", complexity: "basic" });
    ctx.actions.wsCall = async (type) => { calls.push([type]); return type === "padspan_ha/my_apple_devices" ? { devices } : {}; };
    RP.startWalk(ctx);
    RP.walk(ctx, { floors: [], onClose: () => {}, onMade: () => {} });
    for (let i = 0; i < 4; i++) await wait();
    let other = false;
    const card = RP.walk(ctx, { floors: [], onClose: () => {}, onMade: () => {}, onOtherWays: () => { other = true; } });
    return { card, calls, events, ctx, other: () => other };
  };
  const a = await draw([{ name: "Sam's iPhone", model: "iPhone18,3", model_name: "iPhone 17", lidar: false }]);
  const title = find(a.card, n => attr(n, "data-rough") === "walk-title");
  check("lidar: walk: asked once", a.calls.filter(c => c[0] === "padspan_ha/my_apple_devices").length === 1);
  check("lidar: walk: none has it, said as the title", title && title.textContent === "This phone can't scan a room" && /iPhone 17\) has no LiDAR/.test(a.card.textContent), a.card.textContent);
  const ow = find(a.card, n => attr(n, "data-rough") === "walk-other-ways");
  ow.click();
  check("lidar: walk: the other ways open", a.other() && a.ctx.state._roughPlan.open === true && a.ctx.state._roughPlan.walk === null
    && a.events.includes("rough_plan:walk_other_ways") && a.events.includes("rough_plan:walk_lidar_no"), a.events);
  const b = await draw([{ name: "Sam's iPhone", model: "iPhone19,1", model_name: "", lidar: null }]);
  const tb = find(b.card, n => attr(n, "data-rough") === "walk-title");
  check("lidar: walk: unknown keeps today's question", tb && tb.textContent === "Is this the right phone?" && !find(b.card, n => attr(n, "data-rough") === "walk-other-ways"));
  const c = await draw([{ name: "Sam's iPhone", model: "iPhone16,1", model_name: "iPhone 15 Pro", lidar: true }]);
  check("lidar: walk: one with LiDAR, named above the question", /iPhone 15 Pro\) has LiDAR/.test(c.card.textContent) && find(c.card, n => attr(n, "data-rough") === "walk-title").textContent === "Is this the right phone?");
}

console.log(JSON.stringify({ cases, failures }));
