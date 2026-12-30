// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// An iPhone tracked without outside help (2026-12-13), run for real on the shipped views:
//   row:      an iPhone's row on the Overview (Basic and Advanced) never gets the Android steps, its Setup opens
//             Add a phone already named and given to its person, and a linked key shows it done with its room
//   save:     a key saved from a row, or from the IRK Manager's Add & validate, is named and given to its person
//   manager:  the IRK Manager draws Add a phone for an iPhone row, whatever its switches say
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
  { entity_id: "", device_name: "Sam's iPhone", model: "iPhone18,3", manufacturer: "Apple", state: "sensor_not_registered", attributes: {}, person: "person.sam", key_via: "", device_id: "dev-sam" },
  { entity_id: "", device_name: "Alex's iPhone", model: "iPhone16,1", manufacturer: "Apple", state: "sensor_not_registered", attributes: {},
    person: "person.alex", has_irk: true, irk_canonical: KEY, key_via: "phone", device_id: "dev-alex" },
  // A Mac running the Companion app: no phone, its row as it always was.
  { entity_id: "", device_name: "Sam's Mac", model: "MacBookPro18,3", manufacturer: "Apple", state: "sensor_not_registered", attributes: {}, person: "", key_via: "" },
];

function makeCtx(over = {}) {
  const calls = [], events = [];
  const state = { view: "overview", dataMode: "live", _dataModeKnown: true, complexity: "basic", settings: {}, maps: { list: [] }, model: {},
    followedAddrs: new Set(),
    live: { snapshot: { source: "live", rooms: [], ble: { radios: [], advertisements: [], diag: { ok: true, errors: [] } },
      objects: { list: [{ key: KEY, canonical_id: KEY, address: "5A:11:22:33:44:55", all_addresses: ["5A:11:22:33:44:55"], kind: "private_ble", room: "Kitchen" }], summary: {} } } }, ...over };
  const helpers = new Proxy({ el, esc: s => String(s ?? ""), helpBtn: () => el("button", {}, "?"), radioShortId: s => String(s || ""),
    roomColor: () => "#fff", isAway: () => false, awayTimeoutS: () => 120, scannerAddrs: () => new Set(), isScanner: () => false,
    scannerStatus: () => "ok", mapImageUrl: () => "", errorText: e => String(e && e.message || e) }, { get: (t, k) => k in t ? t[k] : quiet() });
  const actions = new Proxy({ renderRooms: () => {}, callWS: async () => ({}), showView: (v) => { state.view = v; }, renderNav: () => {},
    telemetryEvent: (n) => events.push(n), followedHas: () => false,
    followedNoted: (addr) => state.followedAddrs.add(String(addr).toUpperCase()),   // panel.js's: a key the server followed
    wsCall: async (type, msg) => {
      calls.push([type, msg]);
      if (type === "padspan_ha/companion_discover") return { phones: over._phones || PHONES };
      if (type === "padspan_ha/irk_add") {
        // A backend from before device_id and follow refuses them, as voluptuous does.
        if (over._oldBackend && ("device_id" in msg || "follow" in msg)) { const e = new Error("extra keys not allowed"); e.code = "invalid_format"; throw e; }
        return { ok: true, canonical_id: "irk:ffeeddccbbaa99887766554433221100", verified: true, matched_count: 1, followed: !!msg.follow };
      }
      // ws_settings.add_carried: one key added on the server; a person already carrying the most keeps them.
      if (type === "padspan_ha/atlas_carries_add") return over._carriesFull ? { carried: false, atlas_3d_carries: {} }
        : { carried: true, atlas_3d_carries: { [msg.person]: [msg.key] } };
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
  const sam = rowOf("Sam's iPhone"), alex = rowOf("Alex's iPhone"), pixel = rowOf("Pixel"), mac = rowOf("Sam's Mac");
  check(`row: ${mode}: the three phones are drawn`, !!sam && !!alex && !!pixel);
  check(`row: ${mode}: an iPhone is never told about BLE Transmitter`, sam && !/Transmitter/i.test(sam.textContent) && !/already tracked via iBeacon/.test(sam.textContent), sam && sam.textContent);
  check(`row: ${mode}: an Android phone still is`, pixel && /BLE Transmitter sensor not enabled/.test(pixel.textContent), pixel && pixel.textContent);
  check(`row: ${mode}: a Mac is no phone`, mac && /BLE Transmitter sensor not enabled/.test(mac.textContent) && !find(mac, n => attr(n, "data-phone-key")), mac && mac.textContent);
  check(`row: ${mode}: an Android row has no name or person boxes`, pixel && !find(pixel, n => attr(n, "data-key-fields") === ""));
  const setup = find(sam, n => attr(n, "data-phone-key") === "setup");
  check(`row: ${mode}: the iPhone's Setup`, !!setup && setup.textContent === "Setup");
  const done = find(alex, n => attr(n, "data-phone-key") === "done");
  check(`row: ${mode}: a linked key shows it done, with its room`, !!done && /Tracked by its key/.test(done.textContent) && /Tracked by its key · in Kitchen/.test(alex.textContent), alex && alex.textContent);
  check(`row: ${mode}: done is counted once a page`, events.filter(e => e === "phone_key_row_done").length <= 1);
  // Setup opens the key reader's steps, named and given to its person.
  globalThis.alert = () => { throw new Error("an alert"); };
  setup.click();
  const S = ctx.state._irkCapture || {};
  check(`row: ${mode}: Setup fills in its name, person and phone`, S.name === "Sam's iPhone" && S.person === "person.sam" && S.kind === "iphone" && S.deviceId === "dev-sam", S);
  check(`row: ${mode}: Setup opens the IRK Manager`, ctx.state.view === "bluetooth" && ctx.state.btTab === "irk_panel" && ctx.state._iphoneSetup === true);
  check(`row: ${mode}: Basic shows only the steps, Advanced the tab`, mode === "basic"
    ? (ctx.state._focus && ctx.state._focus.part === "iphone_capture" && /Sam's iPhone/.test(ctx.state._focus.title))
    : ctx.state._focus === null || ctx.state._focus === undefined, ctx.state._focus);
  check(`row: ${mode}: Setup is counted`, events.includes("phone_key_row_setup"), events);
  // The help under Add IRK: an iPhone's own, an Android phone's with the menu that exists.
  const helps = all(root, n => n.localName === "div" && /IRK is optional|followed by its key alone/.test(n.textContent || "") && !(n.children || []).length);
  check(`row: ${mode}: each row's own help`, helps.some(n => /followed by its key alone/.test(n.textContent)) &&
    helps.some(n => n.textContent === "IRK is optional — your phone is already tracked via iBeacon. For IRK (enhanced tracking), see Settings → Phone Tracking for extraction methods."), helps.map(n => n.textContent));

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
  const carry = calls.find(c => c[0] === "padspan_ha/atlas_carries_add");
  check(`save: ${mode}: saved under the name typed, tied to this phone and followed`, add && add[1].name === "Sam's phone" && add[1].device_id === "dev-sam" && add[1].follow === true
    && ctx.state.followedAddrs.has("IRK:FFEEDDCCBBAA99887766554433221100"), add);
  check(`save: ${mode}: labelled and given to its person`, label && label[1].label === "Sam's phone" && label[1].address === "irk:ffeeddccbbaa99887766554433221100"
    && carry && carry[1].person === "person.sam" && carry[1].key === "irk:ffeeddccbbaa99887766554433221100", [label, carry]);
  check(`save: ${mode}: counted where, and with a person`, events.includes("phone_key_saved_overview") && events.includes("phone_key_person"), events);
  // An Android row saves exactly as it always did: its own name, no tie, no label, no person.
  const pInput = all(pixel, n => n.localName === "input" && /Paste IRK/.test(n.placeholder || attr(n, "placeholder") || ""))[0];
  const pSave = find(pixel, n => n.localName === "button" && n.textContent === "Save");
  const before = calls.length;
  pInput.value = "aabbccddeeff00112233445566778899"; pSave.click();
  for (let i = 0; i < 8; i++) await wait();
  const after = calls.slice(before);
  check(`save: ${mode}: an Android row saves as before`, after.length === 1 && after[0][0] === "padspan_ha/irk_add"
    && JSON.stringify(after[0][1]) === JSON.stringify({ name: "Pixel", irk_hex: "aabbccddeeff00112233445566778899", force: false }), after);
}

// ── save: a panel newer than its backend (before Home Assistant restarted) still saves the key, untied ────────────
{
  const { ctx, calls } = makeCtx({ complexity: "advanced", _oldBackend: true });
  const root = OV.render(ctx);
  for (let i = 0; i < 12; i++) await wait();
  const sam = find(root, x => x.children && x.children[0] && x.children[0].children && x.children[0].children[0] && x.children[0].children[0].textContent === "Sam's iPhone");
  const inp = all(sam, n => n.localName === "input" && /Paste IRK/.test(n.placeholder || attr(n, "placeholder") || ""))[0];
  inp.value = "ffeeddccbbaa99887766554433221100";
  find(sam, n => n.localName === "button" && n.textContent === "Save").click();
  for (let i = 0; i < 8; i++) await wait();
  const adds = calls.filter(c => c[0] === "padspan_ha/irk_add");
  check("save: old backend: tried once more without the new fields, and saved", adds.length === 2 && adds[0][1].device_id === "dev-sam"
    && !("device_id" in adds[1][1]) && !("follow" in adds[1][1]) && /IRK saved/.test(sam.textContent), [adds, sam.textContent]);
}

// ── save: Add a phone sends its phone only while it is open from its row ─────────────────────────────────────────
// A key pasted from the Mac's Keychain Access (irk_offer_text), saved by its offer (irk_offer_save).
const offerWs = (ctx, sent, over = {}) => {
  const base = ctx.actions.wsCall;
  ctx.actions.wsCall = async (type, msg) => {
    sent.push([type, msg]);
    if (type === "padspan_ha/key_reader_state") return { armed: false, readers: [], offers: [], boards: [] };
    if (type === "padspan_ha/irk_offer_text") return { offer_id: "offer_m", matched_count: 0, verified: false, ...(over.savedAs ? { already_saved_as: over.savedAs } : {}) };
    if (type === "padspan_ha/irk_offer_save") return { saved_as: msg.name, padspan_id: "ps_1", verified: false, already: !!over.savedAs, tracker: over.tracker || "",
      could_not: over.couldNot || [] };
    return base(type, msg);
  };
};
async function pasted(ctx) {
  BT.render(ctx);
  for (let i = 0; i < 6; i++) await wait();                // the boards asked for
  let steps = find(BT.render(ctx), n => attr(n, "data-focus-part") === "iphone_capture");
  find(steps, n => attr(n, "data-capture") === "use-mac").click();
  steps = find(BT.render(ctx), n => attr(n, "data-focus-part") === "iphone_capture");
  find(steps, n => attr(n, "data-capture") === "paste").value = "<key>Remote IRK</key><data>ESIzRFVmd4iZqrvM3e7/AA==</data>";
  find(steps, n => attr(n, "data-capture") === "read").click();
  for (let i = 0; i < 6; i++) await wait();
  return find(BT.render(ctx), n => attr(n, "data-focus-part") === "iphone_capture");
}
const wizardState = () => ({ view: "bluetooth", btTab: "irk_panel", complexity: "advanced", settings: { phone_wizard_enabled: true },
  _irkPanelStatus: { devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: true } });
// The Mac's key is the row's phone only when the owner ticks "This key belongs to …" (it may be their iPad or Watch).
for (const [open, tie] of [[true, true], [true, false], [false, false]]) {
  const { ctx } = makeCtx(wizardState());
  const sent = [];
  offerWs(ctx, sent);
  ctx.state._iphoneSetup = open;
  ctx.state._irkCapture = { name: "Jordan's iPhone", person: "person.sam", deviceId: "dev-alex", rowName: "Alex's iPhone", kind: "iphone", way: "", offers: [], done: "" };
  const steps = await pasted(ctx);
  const box = find(steps, n => attr(n, "data-capture") === "offer-tie");
  check(`save: Add a phone ${open ? "open from the row" : "left"}: ${open ? "asks “This key belongs to Alex's iPhone”" : "no row's phone to ask about"}`,
    open ? (!!box && /This key belongs to Alex's iPhone/.test(box.parentNode.textContent)) : !box, steps.textContent.slice(0, 300));
  if (tie) { box.checked = true; box.dispatchEvent({ type: "change" }); }
  find(steps, n => attr(n, "data-capture") === "offer-save").click();
  for (let i = 0; i < 8; i++) await wait();
  const save = sent.find(c => c[0] === "padspan_ha/irk_offer_save");
  check(`save: Add a phone ${open ? "open from the row" : "left"}, ${tie ? "ticked" : "not ticked"}: ${tie ? "tied to that phone" : "saved untied, followed for its person"}`,
    save && (tie ? save[1].device_id === "dev-alex" : !("device_id" in save[1])) && save[1].follow === true && save[1].person_entity_id === "person.sam", save);
}
{
  // Untied with nobody picked: not followed either.
  const { ctx } = makeCtx(wizardState());
  const sent = [];
  offerWs(ctx, sent);
  ctx.state._iphoneSetup = true;
  ctx.state._irkCapture = { name: "Sam's iPad", person: "", deviceId: "dev-sam", rowName: "Sam's iPhone", kind: "iphone", way: "", offers: [], done: "" };
  const steps = await pasted(ctx);
  find(steps, n => attr(n, "data-capture") === "offer-save").click();
  for (let i = 0; i < 8; i++) await wait();
  const save = sent.find(c => c[0] === "padspan_ha/irk_offer_save");
  check("save: the Mac's key not ticked, nobody picked: untied and not followed", save && !("device_id" in save[1]) && save[1].follow === false, save);
}

// ── save: a key PadSpan already has says as what, and Save names it again for this phone ──────────────────────────
for (const open of [true, false]) {
  const { ctx } = makeCtx(wizardState());
  const sent = [];
  offerWs(ctx, sent, { savedAs: "Sam's Watch" });
  ctx.state._iphoneSetup = open;
  ctx.state._irkCapture = { name: "Sam's iPhone", nameTyped: false, person: "person.sam", deviceId: open ? "dev-sam" : "", kind: "iphone", way: "", offers: [], done: "" };
  const steps = await pasted(ctx);
  const row = find(steps, n => attr(n, "data-capture-offer") === "offer_m");
  check(`save: known key (${open ? "from the row" : "not from a row"}): named, Save names it again`, !!row
    && /PadSpan already has this key as “Sam's Watch”\. Saving names it again\./.test(row.textContent), row && row.textContent);
  if (open) {
    const box = find(row, n => attr(n, "data-capture") === "offer-tie");
    box.checked = true; box.dispatchEvent({ type: "change" });
    find(row, n => attr(n, "data-capture") === "offer-save").click();
    for (let i = 0; i < 8; i++) await wait();
    const save = sent.find(c => c[0] === "padspan_ha/irk_offer_save");
    check("save: known key: ticked, saved for this phone by its offer, followed", save && save[1].offer_id === "offer_m" && save[1].device_id === "dev-sam" && save[1].follow === true, save);
  }
}

// ── manager: the IRK Manager after an iPhone row's Setup, both switches off ──────────────────────────────────────
{
  const { ctx } = makeCtx({ view: "bluetooth", btTab: "irk_panel", complexity: "advanced",
    _irkPanelStatus: { devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: false } });
  const sent = [];
  offerWs(ctx, sent);
  const before = BT.render(ctx);
  check("manager: without the Setup, no wizard as before", !find(before, n => attr(n, "data-focus-part") === "iphone_capture"));
  check("manager: no entries is not called not installed", /No Private BLE Device entries in Home Assistant/.test(before.textContent) && !/not installed/.test(before.textContent));
  ctx.state._iphoneSetup = true;
  ctx.state._irkCapture = { name: "Sam's iPhone", person: "person.sam", kind: "iphone", way: "", offers: [], done: "" };
  BT.render(ctx);
  for (let i = 0; i < 6; i++) await wait();
  let steps = find(BT.render(ctx), n => attr(n, "data-focus-part") === "iphone_capture");
  check("manager: Add a phone's choice is drawn, none of the old steps", !!steps && /How do you want to add this phone\?/.test(steps.textContent)
    && !/BLE Profile|Heart Sensor|Find the key|defaults read/.test(steps.textContent), steps && steps.textContent.slice(0, 400));
  check("manager: a house with no key reader is sent to its page", !!steps && !!find(steps, n => n.localName === "a" && attr(n, "href") === "https://padspan.traks.ca/guides/iphone-key-reader/"));
  find(steps, n => attr(n, "data-capture") === "use-mac").click();
  steps = find(BT.render(ctx), n => attr(n, "data-focus-part") === "iphone_capture");
  const nm = steps && find(steps, n => attr(n, "data-capture") === "name"), pp = steps && find(steps, n => attr(n, "data-capture") === "person");
  check("manager: named and given to its person already", nm && nm.value === "Sam's iPhone" && pp && pp.value === "person.sam");
  // Basic: only Add a phone, under the bar back.
  ctx.state.complexity = "basic";
  ctx.state._focus = { view: "bluetooth", tab: "irk_panel", part: "iphone_capture", title: "Track Sam's iPhone", back: { view: "overview", label: "Overview" } };
  const basic = BT.render(ctx);
  check("manager: Basic shows only Add a phone", !!find(basic, n => attr(n, "data-focus-part") === "iphone_capture") && !/Registered IRK devices/.test(basic.textContent));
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
  check("save: manager: no name, saved under the old default, nobody's", calls.some(c => c[0] === "padspan_ha/irk_add" && c[1].name === "PadSpan Device" && !c[1].device_id)
    && !calls.some(c => c[0] === "padspan_ha/atlas_carries_add" || c[0] === "padspan_ha/settings_set"), calls);
  calls.length = 0;
  irk.value = "ffeeddccbbaa99887766554433221100";
  name.value = "Alex's watch"; person.value = "person.alex";
  addBtn.click(); for (let i = 0; i < 8; i++) await wait();
  const carry = calls.find(c => c[0] === "padspan_ha/atlas_carries_add");
  check("save: manager: saved, labelled and given to its person", calls.some(c => c[0] === "padspan_ha/irk_add" && c[1].name === "Alex's watch")
    && calls.some(c => c[0] === "padspan_ha/object_label_set" && c[1].label === "Alex's watch")
    && carry && carry[1].person === "person.alex" && /^irk:/.test(carry[1].key), calls);
  check("save: manager: counted", events.includes("phone_key_saved_manager"));
  ctx.state._irkPanelStatus = { devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: true };
  const note = find(BT.render(ctx), n => attr(n, "data-irk-add") === "msg");
  check("save: manager: what it said outlasts the redraw", !!note && /Saved “Alex's watch”/.test(note.textContent), note && note.textContent);
  check("save: manager: a generic save is not followed", calls.filter(c => c[0] === "padspan_ha/irk_add").every(c => !c[1].follow && !c[1].device_id));
}

// ── save: the Private BLE card's Add form, and a person whose things are full ─────────────────────────────────────
{
  const { ctx, calls, events } = makeCtx({ view: "bluetooth", btTab: "visualization", complexity: "advanced", _pbleExpanded: true,
    _pbleStatus: { devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: true }, _carriesFull: true });
  const root = BT.render(ctx);
  const person = find(root, n => attr(n, "data-irk-card") === "person");
  check("save: card: the Private BLE card asks whose it is", !!person);
  if (person) {
    const row = person.parentNode;
    const ins = all(row, n => n.localName === "input");
    ins[0].value = "Sam's iPad"; ins[1].value = "ffeeddccbbaa99887766554433221100"; person.value = "person.sam";
    find(row, n => n.localName === "button" && n.textContent === "Add").click();
    for (let i = 0; i < 8; i++) await wait();
    check("save: card: saved and given to its person", calls.some(c => c[0] === "padspan_ha/irk_add" && c[1].name === "Sam's iPad") && calls.some(c => c[0] === "padspan_ha/atlas_carries_add")
      && events.includes("phone_key_saved_card"), calls);
    check("save: card: things full, it says whose-it-is wasn't saved", /Could not save whose it is\./.test(row.textContent), row.textContent);
    ctx.state._pbleStatus = { devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: true };   // the status came back
    const again = BT.render(ctx);
    const msg = find(again, n => attr(n, "data-irk-card") === "msg");
    check("save: card: the note outlasts the redraw", !!msg && /Could not save whose it is\./.test(msg.textContent), msg && msg.textContent);
  }
}

// ── config: the key reader in Bluetooth → ESPHome Configs ─────────────────────────────────────────────────────────
{
  const { ctx } = makeCtx({ view: "bluetooth", btTab: "esphome_configs", complexity: "advanced" });
  const root = BT.render(ctx);
  const pre = all(root, n => n.localName === "pre").map(n => n.textContent).find(t => /irk-capture/.test(t)) || "";
  check("config: the key reader's YAML is there", !!pre);
  check("config: pinned to v1.8.2 in both places", (pre.match(/v1\.8\.2/g) || []).length >= 3 && /ref: v1\.8\.2/.test(pre) && /irk_component_ref: v1\.8\.2/.test(pre));
  check("config: ESP-IDF and its minimum ESPHome", /type: esp-idf/.test(pre) && /min_version: 2026\.12\.0/.test(pre) && /Needs ESPHome 2026\.12 or newer/.test(root.textContent));
  check("config: secrets as placeholders", /key: !secret api_key/.test(pre) && /ssid: !secret wifi_ssid/.test(pre) && /password: !secret ota_password/.test(pre));
  check("config: nothing else runs Bluetooth", !/^\s*(esp32_ble_tracker|bluetooth_proxy|esp32_improv|esp32_ble):/m.test(pre), pre);
  check("config: credited and linked", /Derek Seaman/.test(pre) && /MIT/.test(pre) && !!find(root, n => attr(n, "data-esphome-config-link") === "irk_capture"));
  check("config: its notes: add it to Home Assistant, then Setup, Start and pair; PadSpan sets the profile itself",
    /Bluetooth proxy at the same time/.test(root.textContent) && /Overview → Track Your Phone → Setup on the iPhone's row/.test(root.textContent)
    && /press Start, and pair the phone when PadSpan says/.test(root.textContent) && /PadSpan sets the board up itself: its BLE Profile to Heart Sensor/.test(root.textContent)
    && /Pair only after Start/.test(root.textContent)
    && !/set its BLE Profile to Heart Sensor|Logitech K380|shows it as “IRK Capture”|as its IRK sensor/.test(root.textContent)
    && !/IRK Manager → Track your phone/.test(root.textContent));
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
  check("lidar: walk: none has it, the title names the device", title && title.textContent === "Sam's iPhone (iPhone 17) can't scan a room" && /iPhone 17\) has no LiDAR/.test(a.card.textContent), a.card.textContent);
  const two = L([{ name: "A", model: "iPhone18,3", model_name: "iPhone 17", lidar: false }, { name: "B", model: "iPhone17,3", model_name: "iPhone 16", lidar: false }]);
  check("lidar: several without, counted in the title", two.none && two.title === "None of your 2 iPhones and iPads can scan a room", two);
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

// ── nits (2026-12-13 check): the row's tie after a duplicate, Add a phone's save line red or green, the old
// backend's tie told to restart ─────────────────────────────────────────────────────────────────────────────────
{
  const { ctx, calls } = makeCtx({ complexity: "advanced" });
  const base = ctx.actions.wsCall;
  ctx.actions.wsCall = async (type, msg) => {
    if (type === "padspan_ha/irk_add" && !msg.tie) {
      calls.push([type, msg]);
      const e = new Error("IRK already registered for 'Sam's Watch'"); e.code = "duplicate"; throw e;
    }
    return base(type, msg);
  };
  const root = OV.render(ctx);
  for (let i = 0; i < 12; i++) await wait();
  const sam = find(root, x => x.children && x.children[0] && x.children[0].children && x.children[0].children[0] && x.children[0].children[0].textContent === "Sam's iPhone");
  const input = sam && all(sam, n => n.localName === "input" && /Paste IRK/.test(n.placeholder || attr(n, "placeholder") || ""))[0];
  const saveBtn = sam && find(sam, n => n.localName === "button" && n.textContent === "Save");
  input.value = "ffeeddccbbaa99887766554433221100"; saveBtn.click();
  for (let i = 0; i < 8; i++) await wait();
  check("nits: row: a key PadSpan has already offers this phone's tie, not a Retry", saveBtn.textContent === "It's this phone's key", saveBtn.textContent);
  saveBtn.click();
  for (let i = 0; i < 8; i++) await wait();
  const adds = calls.filter(c => c[0] === "padspan_ha/irk_add");
  check("nits: row: pressed, the same key goes again tied to this phone", adds.length === 2 && adds[1][1].tie === true && adds[1][1].device_id === "dev-sam"
    && /IRK saved/.test(sam.textContent), adds.map(c => c[1]));
}
{
  // Add a phone's save line: red when its name wasn't saved, green with the tracker to come.
  const status = () => ({ devices: [], rpa_count: 0, total_ble_addresses: 0, mobile_apps: [], has_private_ble_integration: true });
  const press = async (over) => {
    const { ctx } = makeCtx({ view: "bluetooth", btTab: "irk_panel", complexity: "advanced", settings: { phone_wizard_enabled: true }, _irkPanelStatus: status() });
    offerWs(ctx, [], over);
    ctx.state._iphoneSetup = true;
    ctx.state._irkCapture = { name: "Sam's iPhone 15", nameTyped: true, person: "person.sam", deviceId: "dev-sam", kind: "iphone", way: "", offers: [], done: "" };
    const steps = await pasted(ctx);
    find(steps, n => attr(n, "data-capture") === "offer-save").click();
    for (let i = 0; i < 8; i++) await wait();
    ctx.state._irkPanelStatus = status();
    return find(BT.render(ctx), n => attr(n, "data-capture") === "msg");
  };
  let m = await press({ couldNot: ["name"] });
  check("nits: steps: its name not saved: the line is red and says so", m && m.style.color === "var(--bt-bad)"
    && /Could not save its name/.test(m.textContent), m && [m.style.color, m.textContent]);
  m = await press({ tracker: "when_heard" });
  check("nits: steps: saved, the tracker once the phone is heard: the line green", m && m.style.color === "var(--bt-good)"
    && /✓ Saved “Sam's iPhone 15”\. The person gets its tracker once PadSpan hears the phone\./.test(m.textContent), m && [m.style.color, m.textContent]);
}
{
  // Another phone's key, pressed as this phone's: refused, and nothing to press again until another key is typed.
  const { ctx, calls } = makeCtx({ complexity: "advanced" });
  const base = ctx.actions.wsCall;
  ctx.actions.wsCall = async (type, msg) => {
    if (type === "padspan_ha/irk_add") {
      calls.push([type, msg]);
      const e = new Error(msg.tie ? "PadSpan already has this key as 'Alex's iPhone', for another phone. It stays that phone's." : "IRK already registered for 'Alex's iPhone'");
      e.code = msg.tie ? "tied_elsewhere" : "duplicate"; throw e;
    }
    return base(type, msg);
  };
  const root = OV.render(ctx);
  for (let i = 0; i < 12; i++) await wait();
  const sam = find(root, x => x.children && x.children[0] && x.children[0].children && x.children[0].children[0] && x.children[0].children[0].textContent === "Sam's iPhone");
  const input = all(sam, n => n.localName === "input" && /Paste IRK/.test(n.placeholder || attr(n, "placeholder") || ""))[0];
  const saveBtn = find(sam, n => n.localName === "button" && n.textContent === "Save");
  input.value = "00112233445566778899aabbccddeeff"; saveBtn.click();
  for (let i = 0; i < 8; i++) await wait();
  saveBtn.click();
  for (let i = 0; i < 8; i++) await wait();
  const parked = saveBtn.disabled === true && saveBtn.textContent === "Save" && /It stays that phone's/.test(sam.textContent);
  input.value = "ffeeddccbbaa99887766554433221100"; input.dispatchEvent({ type: "input" });
  check("nits: row: another phone's key is refused and parked until a different key is typed, which sends no tie",
    parked && saveBtn.disabled === false && saveBtn._tie === false && calls.filter(c => c[0] === "padspan_ha/irk_add").length === 2, { parked, dis: saveBtn.disabled, tie: saveBtn._tie });
}
{
  const { ctx } = makeCtx({});
  ctx.actions.wsCall = async (type, msg) => {
    if (type === "padspan_ha/irk_add" && "tie" in msg) { const e = new Error("extra keys not allowed"); e.code = "invalid_format"; throw e; }
    if (type === "padspan_ha/irk_add") { const e = new Error("IRK already registered for 'x'"); e.code = "duplicate"; throw e; }
    return {};
  };
  let err = null;
  try { await IP.irkAdd(ctx, { name: "x", irk_hex: "ffeeddccbbaa99887766554433221100", device_id: "dev-sam", tie: true, follow: true }); } catch (e) { err = e; }
  check("nits: old backend: its tie says to restart Home Assistant", err && err.code === "needs_restart" && /restart it, then try again/.test(err.message), err && [err.code, err.message]);
}

// ── whose: a phone that calls itself just "iPhone" says whose it is and what it is (2026-12-28) ─────────────────────
// companion_discover's person_name and model_name. An Android phone sends its own beacon, so its row never warns
// "no IRK"; an iPhone, followed by its key alone, still does while it has none.
for (const mode of ["basic", "advanced"]) {
  const phones = [
    { entity_id: "sensor.pixel_8_pro_ble_transmitter", device_name: "Pixel 8 Pro", ibeacon_key: "ibeacon:x:100:40004", is_transmitting: true,
      is_visible: true, is_followed: true, existing_label: "Pixel 8 Pro", state: "Transmitting", attributes: {}, device_id: "dev-pixel",
      person: "", person_name: "", has_irk: false, key_via: "" },
    { entity_id: "", device_name: "iPhone", model: "iPhone18,3", model_name: "iPhone 17", manufacturer: "Apple", state: "sensor_not_registered",
      attributes: {}, person: "person.jordan", person_name: "Jordan", has_irk: true, irk_canonical: KEY, key_via: "phone", device_id: "dev-jordan" },
    { entity_id: "", device_name: "Jordan's iPad", model: "iPad99,9", model_name: "iPad99,9", manufacturer: "Apple", state: "sensor_not_registered",
      attributes: {}, person: "person.jordan", person_name: "Jordan", has_irk: false, key_via: "", device_id: "dev-ipad" },
    { entity_id: "", device_name: "Samsung Galaxy S24", model: "SM-S921B", manufacturer: "samsung", state: "sensor_not_registered",
      attributes: {}, person: "person.sam", person_name: "Sam", has_irk: false, key_via: "", device_id: "dev-sam" },
  ];
  const { ctx } = makeCtx({ complexity: mode, _phones: phones });
  const root = OV.render(ctx);
  for (let i = 0; i < 12; i++) await wait();
  const rowOf = (name) => find(root, x => x.children && x.children[0] && x.children[0].children && x.children[0].children[0] && x.children[0].children[0].textContent === name);
  const jordan = rowOf("iPhone — Jordan"), ipad = rowOf("Jordan's iPad"), pixel = rowOf("Pixel 8 Pro");
  check(`row: ${mode}: a phone called just "iPhone" says whose it is`, !!jordan && !rowOf("iPhone"));
  check(`row: ${mode}: and its model by the name it is sold under`, jordan && /iPhone 17 · Tracked by its key · in Kitchen/.test(jordan.textContent)
    && !/iPhone18,3/.test(jordan.textContent), jordan && jordan.textContent);
  check(`row: ${mode}: a name that says whose already is not said twice`, !!ipad && !rowOf("Jordan's iPad — Jordan"));
  check(`row: ${mode}: a name that only starts like the person's still says whose it is`, !!rowOf("Samsung Galaxy S24 — Sam"));
  check(`row: ${mode}: an iPhone with no key still says so`, ipad && /No IRK/.test(ipad.textContent), ipad && ipad.textContent);
  check(`row: ${mode}: an Android phone is never told it has no key`, pixel && !/no IRK/i.test(pixel.textContent)
    && !!find(pixel, n => n.localName === "button" && n.textContent === "Add IRK"), pixel && pixel.textContent);
}

// ── whose: Add a phone opened from such a row goes by the row's name, with the row's own phone (2026-12-30) ─────────
// Two phones both called "iPhone": the row says "iPhone — Jordan" (phoneRowName), and so do its Setup's title, the name
// it fills in and the Mac way's "This key belongs to …"; the key is tied to that row's own device id.
for (const mode of ["basic", "advanced"]) {
  const phones = [
    { entity_id: "", device_name: "iPhone", model: "iPhone18,3", model_name: "iPhone 17", manufacturer: "Apple", state: "sensor_not_registered",
      attributes: {}, person: "person.jordan", person_name: "Jordan", has_irk: false, key_via: "", device_id: "dev-jordan" },
    { entity_id: "", device_name: "iPhone", model: "iPhone16,1", model_name: "iPhone 15", manufacturer: "Apple", state: "sensor_not_registered",
      attributes: {}, person: "person.alex", person_name: "Alex", has_irk: false, key_via: "", device_id: "dev-alex" },
  ];
  const { ctx } = makeCtx({ complexity: mode, _phones: phones });
  const root = OV.render(ctx);
  for (let i = 0; i < 12; i++) await wait();
  const rowOf = (name) => find(root, x => x.children && x.children[0] && x.children[0].children && x.children[0].children[0] && x.children[0].children[0].textContent === name);
  const jordan = rowOf("iPhone — Jordan"), alex = rowOf("iPhone — Alex");
  check(`row: ${mode}: two phones called "iPhone" are two rows by whose they are`, !!jordan && !!alex);
  find(alex, n => attr(n, "data-phone-key") === "setup").click();
  find(jordan, n => attr(n, "data-phone-key") === "setup").click();
  const S = ctx.state._irkCapture || {};
  check(`row: ${mode}: its Setup names it as the row does, with that row's own phone`, S.name === "iPhone — Jordan" && S.rowName === "iPhone — Jordan"
    && S.deviceId === "dev-jordan" && S.person === "person.jordan", { name: S.name, rowName: S.rowName, deviceId: S.deviceId, person: S.person });
  if (mode === "basic") check("row: basic: its Setup's title is the row's name", ctx.state._focus && ctx.state._focus.title === "Track iPhone — Jordan", ctx.state._focus);
  offerWs(ctx, []);
  ctx.state._irkPanelStatus = wizardState()._irkPanelStatus;
  const steps = await pasted(ctx);
  const box = find(steps, n => attr(n, "data-capture") === "offer-tie");
  check(`row: ${mode}: the Mac way asks “This key belongs to iPhone — Jordan”`, !!box && /This key belongs to iPhone — Jordan/.test(box.parentNode.textContent), steps && steps.textContent.slice(0, 300));
}

console.log(JSON.stringify({ cases, failures }));
