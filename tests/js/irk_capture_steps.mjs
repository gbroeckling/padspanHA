// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Add a phone (views/iphone_irk.js renderAddPhone, the phone wizard's "I have
// an iPhone or Apple Watch", drawn by bluetooth.js), run for real under the
// DOM shim against a mocked server (ws_key_reader.py: key_reader_state.boards,
// key_reader_arm {board_id, minutes}, irk_offer_text {text}, the offers and
// irk_offer_save):
//   choice:  the ways that work for this house now, the recommended one marked
//   reader:  the key reader's steps: Start arms the board, its live line, the
//            offers and Save, Add another phone
//   mac:     Keychain Access's steps, the paste box, irk_offer_text and its words
//   leave:   Back and another screen disarm and drop the unsaved keys
// And the IRK Manager's Auto-detect never saves a board's key under the board's
// name; which saves say the key came from an irk-capture ESP32 (marker).
//
// Run: node tests/js/irk_capture_steps.mjs <repo root>
// Prints one JSON line: { cases: {name: bool}, failures: [...] }.
import { pathToFileURL } from "node:url";

const ROOT = process.argv[2];
const { install, timerQueue } = await import(pathToFileURL(ROOT + "/tests/js/dom_shim.mjs").href);
install(globalThis);
const VIEWS = ROOT + "/custom_components/padspan_ha/www/padspan-ha/views/";
const BT = await import(pathToFileURL(VIEWS + "bluetooth.js").href);
const IP = await import(pathToFileURL(VIEWS + "iphone_irk.js").href);

const cases = {}, failures = [];
const check = (name, ok, info) => { cases[name] = !!ok; if (!ok) failures.push({ name, info }); };
const wait = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise(r => (globalThis._realSetTimeout || setTimeout)(r, 2)); };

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
const find = (root, sel) => root.querySelector(sel);
const KEY = "00112233445566778899aabbccddeeff";

// The IRK Manager with the wizard on, and every WS call it makes.
function screen(answers = {}) {
  const calls = [];
  const state = { view: "bluetooth", btTab: "irk_panel", dataMode: "live", settings: { phone_wizard_enabled: true, atlas_3d_carries: { "person.kim": ["irk:aa"] } },
    _irkPanelStatus: { devices: [], rpa_count: 3, total_ble_addresses: 9, mobile_apps: [], has_private_ble_integration: true },
    live: { snapshot: { ble: { radios: [], advertisements: [], diag: { ok: true, errors: [] } }, objects: { list: [] } } } };
  const hass = { states: {
    "person.sam": { entity_id: "person.sam", state: "home", attributes: { friendly_name: "Sam" } },
    "person.kim": { entity_id: "person.kim", state: "home", attributes: { friendly_name: "Kim" } },
    "light.x": { entity_id: "light.x", state: "on", attributes: {} } } };
  const helpers = new Proxy({ el, esc: s => String(s ?? ""), helpBtn: () => el("button", {}, "?"), radioShortId: s => s, isScanner: () => false, roomColor: () => "#fff",
    errorText: (e) => String((e && e.message) || e) },
    { get: (t, k) => k in t ? t[k] : quiet() });
  const events = [];
  const actions = new Proxy({ followedHas: () => false, renderRooms: () => {}, telemetryEvent: (n) => events.push(n),
    wsCall: async (type, msg) => {
      calls.push([type, msg]);
      if (type in answers) return typeof answers[type] === "function" ? answers[type](msg) : answers[type];
      return {};
    } }, { get: (t, k) => k in t ? t[k] : quiet() });
  const ctx = { hass, state, helpers, actions, toast: () => {} };
  const draw = () => {
    const root = BT.render(ctx);
    let path = null;
    (function walk(n) { if (path || !n) return; const kids = n.children || [];
      if (kids[0] && kids[0].textContent === "I have an iPhone or Apple Watch") { path = n; return; } kids.forEach(walk); })(root);
    return { root, path };
  };
  return { ctx, state, calls, draw, events };
}

const DETECT = {
  "padspan_ha/irk_auto_detect": { found: [{ name: "IRK Capture 1", irk_hex: KEY, source: "irk_capture", already_registered: false, verified: true }],
    capture_devices: [{ name: "IRK Capture 1", has_key: true, profile: "Keyboard", refresh: "IRK Capture 1 Refresh BLE Identity" }] },
  "padspan_ha/irk_add": (m) => ({ ok: true, name: m.name, irk_hex: KEY, canonical_id: `irk:${KEY}`, verified: true, matched_count: 2 }),
  // ws_settings.add_carried on the server's own copy: what another page saved meanwhile (person.lee) is kept.
  "padspan_ha/atlas_carries_add": (m) => ({ carried: true, atlas_3d_carries: { "person.kim": ["irk:aa"], "person.lee": ["irk:cc"], [m.person]: [m.key] } }),
  "padspan_ha/private_ble_status": { devices: [], rpa_count: 3, total_ble_addresses: 9, mobile_apps: [], has_private_ble_integration: true },
};

// ── Add a phone: a mocked server ────────────────────────────────────────────
const IRK = "IRK HR 7F3A";
const BOARD = { board_id: "dev1", name: "Hall key reader", ble_name: IRK, online: true, status: "advertising", profile: "Heart Sensor",
  advertising: true, preparing: false, offline_since: null };
const OLD_OFFER = { offer_id: "offer_old", name_hint: "", matched_count: 0, verified: false, age_s: 900 };
const soon = (min) => new Date(Date.now() + min * 60000).toISOString();
const err = (code, message) => Object.assign(new Error(message), { code });
// The poll's own timer (2 s): run it once, as the browser would.
async function tick() {
  const i = timerQueue.findIndex(x => x && x.ms === 2000);
  if (i < 0) return false;
  const job = timerQueue[i];
  timerQueue[i] = null;
  job.fn();
  await wait(12);
  return true;
}
const pending = () => timerQueue.some(x => x && x.ms === 2000);
// A server whose answers the case changes as it goes (board, offers, armed).
function server(over = {}) {
  const srv = { board: { ...BOARD }, offers: [OLD_OFFER], armed: false, until: soon(10), boards: null, ...over };
  srv.answers = {
    "padspan_ha/key_reader_state": () => ({ armed: srv.armed, armed_until: srv.armed ? srv.until : null, readers: [],
      offers: srv.offers.map(o => ({ ...o })), boards: srv.boards || (srv.board ? [{ ...srv.board }] : []) }),
    "padspan_ha/key_reader_arm": (m) => {
      if (srv.armError) throw srv.armError;
      srv.armed = true;
      return { armed_until: srv.until, board: { ...srv.board, preparing: true, status: "restarting" } };
    },
    "padspan_ha/key_reader_disarm": () => { srv.armed = false; return {}; },
    "padspan_ha/irk_offer_discard": (m) => { srv.offers = srv.offers.filter(o => o.offer_id !== m.offer_id); return { discarded: true }; },
    "padspan_ha/irk_offer_save": (m) => { srv.offers = srv.offers.filter(o => o.offer_id !== m.offer_id);
      return { saved_as: m.name, padspan_id: "ps_1", person_entity_id: m.person_entity_id || null, verified: true, already: false, tracker: "added", could_not: [] }; },
    "padspan_ha/irk_offer_text": (m) => { if (srv.textError) throw srv.textError;
      return { offer_id: "offer_mac", matched_count: srv.heard ? 2 : 0, verified: !!srv.heard, ...(srv.savedAs ? { already_saved_as: srv.savedAs } : {}) }; },
  };
  return srv;
}
async function opened(srv, setup = (s) => {}) {
  timerQueue.forEach((x, i) => { if (x && x.ms === 2000) timerQueue[i] = null; });   // an earlier case's poll is not this one's
  const s = screen(srv.answers);
  setup(s);
  s.draw();                          // the first draw asks key_reader_state for the boards
  await wait(12);
  return s;
}
const way = (path, w) => path && path.querySelector(`[data-add-way="${w}"]`);
const q = (path, k) => path && path.querySelector(`[data-capture="${k}"]`);

// ── choice: the ways that work for this house now ──────────────────────────
{
  const srv = server();
  const s = screen(srv.answers);
  let { path } = s.draw();
  check("choice: it looks for the key reader first", !!q(path, "loading") && s.calls.some(c => c[0] === "padspan_ha/key_reader_state"));
  await wait(12);
  ({ path } = s.draw());
  const t = path.textContent;
  check("choice: it asks how", /How do you want to add this phone\?/.test(t), t);
  const reader = way(path, "reader");
  check("choice: a board online is offered by the name the phone lists, recommended, with Use it", !!reader && /Your key reader “IRK HR 7F3A”/.test(reader.textContent)
    && !!reader.querySelector('[data-capture="recommended"]') && reader.querySelector('[data-capture="use-reader"]').getAttribute("data-board") === "dev1", reader && reader.textContent);
  const mac = way(path, "mac");
  check("choice: the Mac says it is for this Apple Account's own devices, and someone else's phone needs the key reader", !!mac
    && /only devices on the same Apple Account as your Mac \(or paired with it\)/.test(mac.textContent) && /Someone else's phone needs the key reader/.test(mac.textContent)
    && !mac.querySelector('[data-capture="recommended"]'), mac && mac.textContent);
  const make = way(path, "make");
  check("choice: make a key reader: a computer once, the page linked, not recommended beside a board", !!make && /an iPhone can't install it/.test(make.textContent)
    && make.querySelector("a").getAttribute("href") === "https://padspan.traks.ca/guides/iphone-key-reader/" && !make.querySelector('[data-capture="recommended"]'), make && make.textContent);
  check("choice: Android is told this is not its way", /Android phones can't be added this way/.test(t));
  check("choice: one recommended", path.querySelectorAll('[data-capture="recommended"]').length === 1);
  check("choice: no price, one wording", /A small, inexpensive ESP32 board/.test(make.textContent) && !/\$/.test(path.textContent));
  const name = reader.querySelectorAll("span").find(n => n.textContent === IRK);
  check("look: the board's name never breaks", !!name && name.style.whiteSpace === "nowrap");
  check("look: the key reader page link at the cards' 12 px", /font-size:12px/.test(make.querySelector("a").getAttribute("style") || ""));
}
{
  const srv = server({ board: { ...BOARD, online: false, status: "offline", offline_since: "2026-12-28T21:15:00+00:00" } });
  const s = await opened(srv);
  const { path } = s.draw();
  const off = way(path, "reader-offline");
  check("choice: a board offline says since when and to plug it in, with no Use it", !!off && /Offline since .+: plug it in where it has Wi-Fi\./.test(off.textContent)
    && !path.querySelector('[data-capture="use-reader"]') && !way(path, "reader"), off && off.textContent);
  check("choice: only an offline board: nothing is marked recommended, its plug-it-in line leads (as the app does)", !path.querySelector('[data-capture="recommended"]')
    && path.querySelectorAll("[data-add-way]")[0] === off);
}
{
  // A board PadSpan is restarting (its last use being put back): key_reader_state says online and "restarting", so it
  // is offered, Use it, with words that it is getting ready; Start arms it (the server takes the put-back over).
  const srv = server({ board: { ...BOARD, online: true, status: "restarting", preparing: false } });
  const s = await opened(srv);
  let { path } = s.draw();
  const reader = way(path, "reader");
  check("choice: a board PadSpan is restarting is offered, with Use it and getting-ready words", !!reader && !way(path, "reader-offline")
    && !!q(reader, "use-reader") && /It's restarting after its last use: Start gets it ready\./.test(reader.textContent)
    && !!reader.querySelector('[data-capture="recommended"]'), reader && reader.textContent);
  q(reader, "use-reader").click();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(12);
  ({ path } = s.draw());
  check("reader: Start on a restarting board arms it, getting it ready", s.calls.some(c => c[0] === "padspan_ha/key_reader_arm" && c[1].board_id === "dev1")
    && q(path, "status").textContent === "Getting the key reader ready…", q(path, "status") && q(path, "status").textContent);
  await IP.leaveAddPhone(s.ctx);
}
{
  // A board whose last use PadSpan couldn't put back (problem "restore": it was away then): offered as usual, with
  // words that Start, and being done, puts its settings back (the server carries the put-back into that arming).
  const words = /PadSpan couldn't put the key reader's settings back after its last use\. Use it and press Start: they go back when you're done\./;
  const srv = server({ board: { ...BOARD, problem: "restore" } });
  const s = await opened(srv);
  const { path } = s.draw();
  const reader = way(path, "reader");
  check("choice: a board PadSpan couldn't put back says so, offered with Use it", !!reader && !!q(reader, "use-reader")
    && words.test(reader.textContent) && !/restarting/.test(reader.textContent)
    && !!reader.querySelector('[data-capture="recommended"]'), reader && reader.textContent);
  const plain = await opened(server());
  const other = way(plain.draw().path, "reader");
  check("choice: a board with nothing owed says nothing of it", !!other && !words.test(other.textContent), other && other.textContent);
}
for (const [label, srv] of [["no board", server({ board: null })],
                            ["an older PadSpan", Object.assign(server(), { answers: { "padspan_ha/key_reader_state": () => { throw err("unknown_command", "Unknown command."); } } })]]) {
  const s = await opened(srv);
  const { path } = s.draw();
  check(`choice: ${label}: the key reader is hidden, make one is recommended`, !way(path, "reader") && !way(path, "reader-offline")
    && !!way(path, "make").querySelector('[data-capture="recommended"]') && !!way(path, "mac"), path.textContent);
}

// ── reader: the key reader's steps ──────────────────────────────────────────
{
  const srv = server();
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click();
  ({ path } = s.draw());
  const t = path.textContent;
  check("reader: its name and whose it is come first, then iPhone or Apple Watch, then Start", /1\. Its name, and whose it is/.test(t)
    && t.indexOf("1. Its name") < t.indexOf("2. iPhone or Apple Watch?") && t.indexOf("2. iPhone") < t.indexOf("3. Pair it with the key reader")
    && !!q(path, "name") && !!q(path, "person") && !!q(path, "start"), t);
  const opts = q(path, "person").children.map(o => o.textContent);
  check("reader: the people to pick from are Home Assistant's", JSON.stringify(opts) === JSON.stringify(["Nobody in particular", "Kim", "Sam"]), opts);
  check("reader: none of the old steps: no BLE Profile first, no Forget step, no Refresh BLE Identity to press",
    !/BLE Profile|Heart Sensor|Logitech|Forget This Device|Refresh BLE Identity|Find the key|IRK sensor/.test(t), t);
  check("reader: the footnote about the pairing", /You can remove the pairing on the phone afterwards; PadSpan doesn't need it\./.test(q(path, "footnote").textContent));
  check("reader: nothing is armed before Start", !s.calls.some(c => c[0] === "padspan_ha/key_reader_arm") && !pending());

  q(path, "start").click();
  await wait(12);
  const arm = s.calls.find(c => c[0] === "padspan_ha/key_reader_arm");
  check("reader: Start arms that board for 10 minutes", !!arm && JSON.stringify(arm[1]) === JSON.stringify({ board_id: "dev1", minutes: 10 }), arm);
  ({ path } = s.draw());
  check("reader: getting it ready while PadSpan prepares it, no pairing words yet", q(path, "status").textContent === "Getting the key reader ready…"
    && q(path, "pair").textContent === "" && q(path, "status").getAttribute("data-status") === "preparing", q(path, "status").textContent);
  check("reader: the live line is polled every 2 s", pending());

  await tick();                                   // ready: advertising
  check("look: the tap line is not muted, a bit bold; waiting is not dimmed", !/muted/.test(q(path, "pair").className || "")
    && /font-weight:600/.test(q(path, "pair").getAttribute("style")) && !q(path, "status").style.color, q(path, "status").style.color);
  check("reader: ready: waiting for a phone, and where the iPhone taps the name", q(path, "status").textContent === "Waiting for a phone…"
    && /On the iPhone, open Settings → Bluetooth and tap “IRK HR 7F3A”, then Pair\./.test(q(path, "pair").textContent), q(path, "pair").textContent);
  check("reader: an offer from before it opened is not this view's", !path.querySelector('[data-capture-offer="offer_old"]'));
  path.querySelector('[data-capture-kind="watch"]').click();
  ({ path } = s.draw());
  check("reader: an Apple Watch taps it under Health Devices", /On the watch, open Settings → Bluetooth and tap “IRK HR 7F3A” under Health Devices\./.test(q(path, "pair").textContent)
    && path.querySelector('[data-capture-kind="watch"]').attributes["aria-pressed"] === "true", q(path, "pair").textContent);
  path.querySelector('[data-capture-kind="iphone"]').click();
  ({ path } = s.draw());
  check("reader: still armed after a redraw, one poll only", s.calls.filter(c => c[0] === "padspan_ha/key_reader_arm").length === 1
    && timerQueue.filter(x => x && x.ms === 2000).length === 1);

  srv.board.status = "pairing";
  await tick();
  check("reader: pairing…", q(path, "status").textContent === "Pairing…");
  // The phone shared no key: the board has a new name by then, the words name the one the phone paired with.
  srv.board.status = "no_irk"; srv.board.ble_name = "IRK HR 0B1C";
  await tick();
  check("reader: no_irk (a server without result): forget the name it paired with, then tap the new one, and no pairing words beside it",
    q(path, "status").textContent === "That phone paired but didn't share its key: on it, forget “IRK HR 7F3A” in Settings → Bluetooth, then tap “IRK HR 0B1C”."
    && q(path, "pair").textContent === "", q(path, "status").textContent);
  srv.board.status = "advertising";
  await tick();
  check("reader: the no_irk words are held until the next pairing", /forget “IRK HR 7F3A”/.test(q(path, "status").textContent), q(path, "status").textContent);
  srv.board.status = "captured";
  srv.offers.unshift({ offer_id: "offer_new", name_hint: "", matched_count: 2, verified: true, age_s: 1 });
  await tick();
  check("reader: key received ✓", q(path, "status").textContent === "Key received ✓");
  const row = path.querySelector('[data-capture-offer="offer_new"]');
  check("reader: the offer shows as soon as it comes, named by what the phone paired with, heard now", !!row && /A key from “IRK HR 7F3A”, heard right now/.test(row.textContent), row && row.textContent);
  q(row, "offer-save").click();
  await wait(12);
  check("reader: no name, no save", !s.calls.some(c => c[0] === "padspan_ha/irk_offer_save") && /Type its name first/.test(row.textContent), row.textContent);
  s.state._irkCapture.name = "Kim's iPhone";
  s.state._irkCapture.person = "person.sam";
  ({ path } = s.draw());
  q(path.querySelector('[data-capture-offer="offer_new"]'), "offer-save").click();
  await wait(12);
  const save = s.calls.find(c => c[0] === "padspan_ha/irk_offer_save");
  check("reader: Save saves the offer on the server under the name, for the person", !!save
    && JSON.stringify(save[1]) === JSON.stringify({ offer_id: "offer_new", name: "Kim's iPhone", follow: true, person_entity_id: "person.sam" }), save);
  check("reader: the save is counted where it was made", s.events.includes("phone_key_saved_capture") && s.events.includes("phone_key_person"), s.events);
  s.draw(); await wait(12);                       // the saved key reloads the IRK Manager's status first
  ({ path } = s.draw());
  check("reader: saved: it says so, the name cleared, and Add another phone is offered", /✓ Saved “Kim's iPhone”\./.test(q(path, "msg").textContent)
    && s.state._irkCapture.name === "" && !!q(path, "another") && !path.querySelector('[data-capture-offer="offer_new"]'), q(path, "msg").textContent);
  const arms = s.calls.filter(c => c[0] === "padspan_ha/key_reader_arm").length;
  q(path, "another").click();
  await wait(12);
  check("reader: Add another phone keeps it armed, not armed again with time left", s.calls.filter(c => c[0] === "padspan_ha/key_reader_arm").length === arms
    && !!s.state._irkCapture.armedUntil && s.state._irkCapture.done === "");
  ({ path } = s.draw());
  await tick();
  check("reader: Add another phone clears Key received ✓", q(path, "status").textContent === "Waiting for a phone…", q(path, "status").textContent);
  s.state._irkCapture.armedUntil = soon(1);       // near the end
  s.state._irkCapture.done = "✓ Saved “Sam's iPad”.";
  ({ path } = s.draw());
  q(path, "another").click();
  await wait(12);
  check("reader: near the end, Add another phone arms it again", s.calls.filter(c => c[0] === "padspan_ha/key_reader_arm").length === arms + 1);
  // Leaving the screen: the next poll disarms it and drops the keys this view got and didn't save.
  srv.offers.unshift({ offer_id: "offer_unsaved", name_hint: "", matched_count: 0, verified: false, age_s: 1 });
  await tick();
  s.state.view = "overview";
  await tick();
  check("leave: another screen disarms the key reader", s.calls.some(c => c[0] === "padspan_ha/key_reader_disarm") && !pending());
  const dropped = s.calls.filter(c => c[0] === "padspan_ha/irk_offer_discard").map(c => c[1].offer_id);
  check("leave: and drops only the keys this view got and didn't save", JSON.stringify(dropped) === JSON.stringify(["offer_unsaved"]), dropped);
  check("leave: it opens on the choice again", s.state._irkCapture.way === "" && s.state._irkCapture.boards === undefined);
}
{
  // The status words, each of the board's states (ws_key_reader.py, irk_capture_session.cpp).
  const L = (b, paired) => IP.boardLine(b, paired);
  const B = (x) => ({ ...BOARD, ...x });
  check("reader: words: preparing and restarting", L(B({ preparing: true })).key === "preparing" && L(B({ status: "restarting" })).text === "Getting the key reader ready…");
  check("reader: words: offline", L(B({ online: false, status: "offline" })).text === "The key reader is offline: plug it in where it has Wi-Fi.");
  check("reader: words: gone from Home Assistant", L(null).text === "The key reader is no longer in Home Assistant.");
  check("reader: words: idle and advertising wait", L(B({ status: "idle" })).text === "Waiting for a phone…" && L(B({ status: "advertising" })).key === "waiting");
  check("reader: words: pairing and capturing", L(B({ status: "pairing" })).text === "Pairing…" && L(B({ status: "capturing" })).key === "pairing");
  check("reader: words: captured", L(B({ status: "captured" })).text === "Key received ✓");
  check("reader: words: no_irk names the old name, then the new one", L(B({ ble_name: "IRK HR 0B1C" }), { kind: "no_irk", ble_name: "IRK HR 7F3A" }).text
    === "That phone paired but didn't share its key: on it, forget “IRK HR 7F3A” in Settings → Bluetooth, then tap “IRK HR 0B1C”.");
  check("reader: words: no_irk while the new name is not there yet: never a name that is gone", /forget “IRK HR 7F3A” in Settings → Bluetooth, then wait for the key reader's new name\./
    .test(L(B({ preparing: true }), { kind: "no_irk", ble_name: "IRK HR 7F3A" }).text) && !/tap/.test(L(B({ preparing: true }), { kind: "no_irk", ble_name: "IRK HR 7F3A" }).text));
  check("reader: words: failed", L(B({}), { kind: "failed", ble_name: "IRK HR 7F3A" }).text === "The pairing failed: tap “IRK HR 7F3A” on the phone again."
    && L(B({ preparing: true }), { kind: "failed" }).text === "The pairing failed. Getting the key reader ready for the next try…");
  check("reader: words: reconnected", L(B({}), { kind: "reconnected", ble_name: "IRK HR 7F3A" }).text === "A phone that paired before reconnected; nothing new to save.");
  check("reader: words: captured is held over the next preparing", L(B({ preparing: true }), { kind: "captured" }).text === "Key received ✓");
  check("reader: words: no result held: the status alone", L(B({ status: "captured" }), null).key === "waiting" && L(B({ status: "no_irk" })).key === "no_irk");
  check("reader: words: waiting is not dimmed", L(B({})).tone === "plain");
  check("reader: words: a setting PadSpan couldn't make names it", /couldn't set the key reader's “BLE Advertising”/.test(L(B({ problem: "advertising" })).text));
}
for (const [code, said] of [["board_offline", /The key reader is offline: plug it in where it has Wi-Fi\./], ["not_found", /no longer in Home Assistant/]]) {
  const srv = server({ armError: err(code, "refused") });
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(12);
  ({ path } = s.draw());
  check(`reader: refused (${code}): said, Start again, nothing polled`, said.test(q(path, "arm-msg").textContent) && !!q(path, "start") && !pending(), q(path, "arm-msg") && q(path, "arm-msg").textContent);
}
{
  // The server stopped waiting (its 10 minutes): Start comes back with why.
  const srv = server();
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click(); s.draw();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(12);
  s.draw();
  srv.armed = false;
  await tick();
  ({ path } = s.draw());
  check("reader: the server stopped waiting before its 10 minutes: said plainly, Start again", !!q(path, "start")
    && q(path, "arm-msg").textContent === "The key reader stopped waiting. Press Start to start again." && !pending(), q(path, "arm-msg").textContent);
  // Its 10 minutes really up: said so.
  q(path, "start").click();
  await wait(12);
  s.draw();
  s.state._irkCapture.armedUntil = new Date(Date.now() - 1000).toISOString();
  await tick();
  ({ path } = s.draw());
  check("reader: the 10 minutes up: said so", /PadSpan stopped waiting after 10 minutes/.test(q(path, "arm-msg").textContent), q(path, "arm-msg").textContent);
}
{
  // Back: disarmed at once.
  const srv = server();
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(12);
  ({ path } = s.draw());
  q(path, "back").click();
  await wait(12);
  ({ path } = s.draw());
  check("leave: Back disarms at once and shows the choice again", s.calls.some(c => c[0] === "padspan_ha/key_reader_disarm") && s.state._irkCapture.way === ""
    && !pending() && (!!q(path, "loading") || /How do you want/.test(path.textContent)));
}

// ── mac: Keychain Access, pasted ────────────────────────────────────────────
// A made-up Keychain password text (the Mac's plist), never a real key.
const PLIST = '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>Remote IRK</key><data>ESIzRFVmd4iZqrvM3e7/AA==</data></dict></plist>';
{
  const srv = server({ board: null });
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-mac").click();
  ({ path } = s.draw());
  const steps = q(path, "mac-steps");
  const st = steps ? steps.children.map(li => li.textContent) : [];
  check("mac: the Keychain steps, in plain words", st.length === 4 && /open Keychain Access: press ⌘ Space/.test(st[0]) && /Open Keychain Access/.test(st[0])
    && /search box at the top right/.test(st[1]) && /iCloud \(or Local Items\)/.test(st[1])
    && /8-4-4-4-12/.test(st[2]) && /Account starting with Public and Where BluetoothLE/.test(st[2])
    && /Show password/.test(st[3]) && /⌘ A/.test(st[3]), st);
  check("mac: only for this Apple Account's devices; someone else's phone needs the key reader",
    /same Apple Account as your Mac/.test(q(path, "mac-who").textContent) && /Someone else's phone needs the key reader/.test(q(path, "mac-who").textContent));
  check("mac: a multi-line paste box and Read the key", !!q(path, "paste") && q(path, "paste").localName === "textarea"
    && q(path, "paste").getAttribute("placeholder") === "Paste everything from the password box" && q(path, "read").textContent === "Read the key");
  check("mac: no dead Terminal command anywhere", !/defaults read|bluetoothd|Terminal/.test(path.textContent));
  q(path, "read").click();
  await wait(12);
  check("mac: nothing pasted, nothing sent", !s.calls.some(c => c[0] === "padspan_ha/irk_offer_text") && /Paste the text from the password box first/.test(q(path, "paste-msg").textContent));
  q(path, "paste").value = PLIST;
  q(path, "read").click();
  await wait(12);
  const sent = s.calls.find(c => c[0] === "padspan_ha/irk_offer_text");
  check("mac: Read the key sends the whole text to irk_offer_text", !!sent && sent[1].text === PLIST && Object.keys(sent[1]).length === 1, sent);
  ({ path } = s.draw());
  check("mac: read, not heard now: it says it can still be saved", /PadSpan doesn't hear this phone right now; you can still save it/.test(q(path, "paste-msg").textContent), q(path, "paste-msg").textContent);
  check("mac: the text is not kept on the page once read", q(path, "paste").value === "" && !s.state._irkCapture.paste);
  const row = path.querySelector('[data-capture-offer="offer_mac"]');
  check("mac: the offer shows, from Keychain Access", !!row && /A key from “Keychain Access”/.test(row.textContent), row && row.textContent);
  s.state._irkCapture.name = "Sam's iPad";
  ({ path } = s.draw());
  q(path.querySelector('[data-capture-offer="offer_mac"]'), "offer-save").click();
  await wait(12);
  const save = s.calls.find(c => c[0] === "padspan_ha/irk_offer_save");
  check("mac: Save saves it by its offer, nobody picked: not followed", !!save && JSON.stringify(save[1]) === JSON.stringify({ offer_id: "offer_mac", name: "Sam's iPad", follow: false }), save);
  check("mac: no key reader is armed for the Mac", !s.calls.some(c => c[0] === "padspan_ha/key_reader_arm"));
}
{
  const srv = server({ board: null, heard: true, savedAs: "Sam's iPhone" });
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-mac").click();
  ({ path } = s.draw());
  q(path, "paste").value = PLIST;
  q(path, "read").click();
  await wait(12);
  ({ path } = s.draw());
  const row = path.querySelector('[data-capture-offer="offer_mac"]');
  check("mac: heard now: it says so", /Read ✓ PadSpan hears this phone right now\./.test(q(path, "paste-msg").textContent) && /heard right now/.test(row.textContent));
  check("mac: one PadSpan already has: Save names it again", /PadSpan already has this key as “Sam's iPhone”\. Saving names it again\./.test(row.textContent));
  q(path, "back").click();
  await wait(12);
  check("leave: Back from the Mac drops the unsaved key, nothing disarmed", s.calls.some(c => c[0] === "padspan_ha/irk_offer_discard" && c[1].offer_id === "offer_mac")
    && !s.calls.some(c => c[0] === "padspan_ha/key_reader_disarm"));
}
for (const [code, message, said] of [
    ["invalid", "Could not parse IRK. Enter 32 hex chars or base64.", /That entry has no phone key: try the next one with Public under Account\./],
    ["not_an_irk", "That is the iBeacon UUID of 'Kitchen tag', not a phone key.", /^That's a beacon's ID, not a phone key: try the next entry with Public under Account\.$/],
    ["unknown_command", "Unknown command.", /Home Assistant has not restarted since PadSpan's update/]]) {
  const srv = server({ board: null, textError: err(code, message) });
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-mac").click();
  ({ path } = s.draw());
  q(path, "paste").value = "Public 1A2B";
  q(path, "read").click();
  await wait(12);
  check(`mac: ${code}: said in plain words, no offer`, said.test(q(path, "paste-msg").textContent) && !path.querySelector("[data-capture-offer]")
    && q(path, "paste-msg").style.color === "var(--bt-bad)", q(path, "paste-msg").textContent);
}

// ── reader: a server that holds the result, and says where each offer came from ──────────────────────────────
{
  const srv = server();
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click(); s.draw();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(12);
  ({ path } = s.draw());
  srv.board.result = null;
  srv.offers.unshift({ offer_id: "offer_pasted", name_hint: "", matched_count: 0, verified: false, age_s: 1, source: "pasted", board_id: null },
                     { offer_id: "offer_other_board", name_hint: "", matched_count: 0, verified: false, age_s: 1, source: "irk_capture", board_id: "dev2" },
                     { offer_id: "offer_mac_reader", name_hint: "Kim's iPhone", matched_count: 0, verified: false, age_s: 1, source: "iphone_reader", board_id: null },
                     { offer_id: "offer_this_board", name_hint: "", matched_count: 1, verified: true, age_s: 1, source: "irk_capture", board_id: "dev1" });
  // A capture: the result held, the board preparing while it takes its new name.
  Object.assign(srv.board, { status: "advertising", preparing: true, ble_name: IRK, result: { kind: "captured", at: "2026-12-29T18:00:00Z", ble_name: IRK } });
  await tick();
  const shown = path.querySelectorAll("[data-capture-offer]").map(n => n.getAttribute("data-capture-offer"));
  check("reader: only this board's captures, never a pasted key, another board's or the Mac reader's", JSON.stringify(shown) === JSON.stringify(["offer_this_board"]), shown);
  check("reader: result: Key received ✓ held while the board takes its new name, no tap words for the old name",
    q(path, "status").textContent === "Key received ✓" && q(path, "pair").textContent === "", [q(path, "status").textContent, q(path, "pair").textContent]);
  Object.assign(srv.board, { preparing: false, ble_name: "IRK HR 0B1C" });
  await tick();
  check("reader: result: then the new name to tap", q(path, "status").textContent === "Key received ✓" && /tap “IRK HR 0B1C”/.test(q(path, "pair").textContent));
  // The next phone shares no key.
  Object.assign(srv.board, { status: "advertising", preparing: true, result: { kind: "no_irk", at: "2026-12-29T18:02:00Z", ble_name: "IRK HR 0B1C" } });
  await tick();
  check("reader: result: no_irk while the new name isn't there: forget the old one, wait", /forget “IRK HR 0B1C” in Settings → Bluetooth, then wait for the key reader's new name/
    .test(q(path, "status").textContent), q(path, "status").textContent);
  Object.assign(srv.board, { preparing: false, ble_name: "IRK HR 5D6E" });
  await tick();
  check("reader: result: no_irk names the old name, then the new one", q(path, "status").textContent
    === "That phone paired but didn't share its key: on it, forget “IRK HR 0B1C” in Settings → Bluetooth, then tap “IRK HR 5D6E”.", q(path, "status").textContent);
  srv.board.result = { kind: "reconnected", at: "2026-12-29T18:03:00Z", ble_name: "IRK HR 5D6E" };
  await tick();
  check("reader: result: a phone that paired before reconnected", q(path, "status").textContent === "A phone that paired before reconnected; nothing new to save.");
  srv.board.result = { kind: "captured", at: "2026-12-29T18:04:00Z", ble_name: "IRK HR 5D6E" };
  await tick();
  s.state._irkCapture.done = "✓ Saved “Sam's iPad”.";
  ({ path } = s.draw());
  q(path, "another").click();
  await wait(12);
  ({ path } = s.draw());
  await tick();
  check("reader: result: Add another phone clears Key received ✓ though the server still holds it", q(path, "status").textContent === "Waiting for a phone…", q(path, "status").textContent);
  srv.board.result = null; srv.board.status = "pairing";
  await tick();
  srv.board.result = { kind: "captured", at: "2026-12-29T18:06:00Z", ble_name: "IRK HR 5D6E" }; srv.board.status = "advertising";
  await tick();
  check("reader: result: the next phone's key received shows again", q(path, "status").textContent === "Key received ✓");
}

// ── leave: every way out runs the same leave, the Mac way's offer too ────────────────────────────────────────
for (const how of ["panel's leave (a menu pick, a link, Basic's Back)", "another Bluetooth tab"]) {
  const srv = server({ board: null });
  const s = await opened(srv);
  let { path, root } = s.draw();
  q(path, "use-mac").click();
  ({ path } = s.draw());
  q(path, "paste").value = PLIST;
  q(path, "read").click();
  await wait(12);
  ({ path, root } = s.draw());
  check(`leave: ${how}: the Mac's offer is there first`, !!path.querySelector('[data-capture-offer="offer_mac"]'));
  if (how.startsWith("panel")) {
    // panel.js _leaveKeySteps calls this hook, from every way out of the screen.
    s.state._irkCapture.leave();
  } else {
    root.querySelectorAll("button").find(b => b.getAttribute("role") === "tab" && b.textContent !== "IRK Manager" && !/active/.test(b.className)).click();
  }
  await wait(12);
  check(`leave: ${how}: the Mac's unsaved offer is dropped, nothing disarmed, the choice again`,
    s.calls.some(c => c[0] === "padspan_ha/irk_offer_discard" && c[1].offer_id === "offer_mac")
    && !s.calls.some(c => c[0] === "padspan_ha/key_reader_disarm") && s.state._irkCapture.way === "", s.calls.map(c => c[0]));
}
{
  // The key reader armed, left through panel.js's leave: disarmed, its offers dropped.
  const srv = server();
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click(); s.draw();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(12);
  s.draw();
  srv.offers.unshift({ offer_id: "offer_r", name_hint: "", matched_count: 0, verified: false, age_s: 1, source: "irk_capture", board_id: "dev1" });
  await tick();
  s.state._irkCapture.leave();
  await wait(12);
  check("leave: panel's leave with the key reader armed: disarmed, its offer dropped, no poll left",
    s.calls.some(c => c[0] === "padspan_ha/key_reader_disarm") && s.calls.some(c => c[0] === "padspan_ha/irk_offer_discard" && c[1].offer_id === "offer_r") && !pending(), [s.calls.map(c => c[0]), pending(), s.state._irkCapture.offers]);
  const n = s.calls.length;
  s.state._irkCapture.leave();
  await wait(12);
  check("leave: nothing open, nothing sent", s.calls.length === n);
}

// ── leave: left while Start is still on its way ─────────────────────────────────────────────────────────────────
{
  const srv = server();
  let answer = null;
  const real = srv.answers["padspan_ha/key_reader_arm"];
  srv.answers["padspan_ha/key_reader_arm"] = (m) => new Promise(res => { answer = () => res(real(m)); });
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(4);
  s.state._irkCapture.leave();                    // panel.js's leave, the arm not back yet
  await wait(4);
  check("leave: with Start on its way, nothing to disarm yet", !s.calls.some(c => c[0] === "padspan_ha/key_reader_disarm"));
  answer();
  await wait(12);
  const order = s.calls.map(c => c[0]).filter(c => /key_reader_(arm|disarm)/.test(c));
  check("leave: the arm comes back after leaving: disarmed at once, nothing polled, nothing armed on the page",
    JSON.stringify(order) === JSON.stringify(["padspan_ha/key_reader_arm", "padspan_ha/key_reader_disarm"]) && !pending()
    && !s.state._irkCapture.armedUntil && s.state._irkCapture.way === "", order);
}
{
  // Not left: the arm coming back late arms the page as ever.
  const srv = server();
  let answer = null;
  const real = srv.answers["padspan_ha/key_reader_arm"];
  srv.answers["padspan_ha/key_reader_arm"] = (m) => new Promise(res => { answer = () => res(real(m)); });
  const s = await opened(srv);
  let { path } = s.draw();
  q(path, "use-reader").click();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(4);
  answer();
  await wait(12);
  check("leave: not left, a late arm arms the page", !!s.state._irkCapture.armedUntil && !s.calls.some(c => c[0] === "padspan_ha/key_reader_disarm"));
}

// ── mac: from a phone's row, the pasted key is that phone's only when the owner says so ────────────────────────
for (const tie of [false, true]) {
  const srv = server({ board: null });
  const s = await opened(srv, (x) => {
    x.state._iphoneSetup = true;
    x.state._irkCapture = { name: "Sam's iPhone", person: "", deviceId: "dev-sam", rowName: "Sam's iPhone", kind: "iphone", way: "", offers: [], done: "" };
  });
  let { path } = s.draw();
  q(path, "use-mac").click();
  ({ path } = s.draw());
  q(path, "paste").value = PLIST;
  q(path, "read").click();
  await wait(12);
  ({ path } = s.draw());
  const row = path.querySelector('[data-capture-offer="offer_mac"]');
  const box = q(row, "offer-tie");
  check(`mac: from a row (${tie ? "ticked" : "not ticked"}): the offer asks “This key belongs to Sam's iPhone”, unticked at first`,
    !!box && box.checked === false && /This key belongs to Sam's iPhone/.test(row.textContent), row && row.textContent);
  if (tie) { box.checked = true; box.dispatchEvent({ type: "change" }); }
  q(row, "offer-save").click();
  await wait(12);
  const save = s.calls.find(c => c[0] === "padspan_ha/irk_offer_save");
  check(`mac: from a row, ${tie ? "ticked: tied to that phone and followed" : "not ticked: untied, nobody picked, not followed"}`, !!save
    && (tie ? save[1].device_id === "dev-sam" && save[1].follow === true : !("device_id" in save[1]) && save[1].follow === false), save);
}
{
  // The key reader way is the phone being paired: no question on its offers.
  const srv = server();
  const s = await opened(srv, (x) => { x.state._iphoneSetup = true;
    x.state._irkCapture = { name: "Sam's iPhone", person: "", deviceId: "dev-sam", rowName: "Sam's iPhone", kind: "iphone", way: "", offers: [], done: "" }; });
  let { path } = s.draw();
  q(path, "use-reader").click(); s.draw();
  ({ path } = s.draw());
  q(path, "start").click();
  await wait(12);
  ({ path } = s.draw());
  srv.offers.unshift({ offer_id: "offer_k", name_hint: "", matched_count: 1, verified: true, age_s: 1, source: "irk_capture", board_id: "dev1" });
  await tick();
  const row = path.querySelector('[data-capture-offer="offer_k"]');
  check("mac: the key reader's offer asks nothing (the phone being paired is the row's)", !!row && !q(row, "offer-tie"));
}

// ── Which saves say the key came from an irk-capture ESP32 ─────────────────
{
  // Add & validate with no Auto-detect run: saved as before.
  const s = screen(DETECT);
  const { root } = s.draw();
  const inputs = root.querySelectorAll("input");
  const nameBox = inputs.find(i => (i.attributes.placeholder || "").startsWith("Device name"));
  const keyBox = inputs.find(i => (i.attributes.placeholder || "").startsWith("IRK (hex, base64"));
  nameBox.value = "Sam's iPad"; keyBox.value = KEY;
  root.querySelectorAll("button").find(b => b.textContent === "Add & validate").click();
  await wait(12);
  const add = s.calls.find(c => c[0] === "padspan_ha/irk_add");
  check("marker: Add & validate sends none", !!add && add[1].name === "Sam's iPad" && !("via" in add[1]), add);
}
// The IRK Manager: Auto-detect puts an irk-capture ESP32's key in the box; that
// key, added as it is (straight away, or after Test only), is one; edited to
// another key first, it is not.
for (const [label, test, edit] of [["added as Auto-detect put it", false, ""], ["after Test only", true, ""],
                                   ["edited to another key first", false, "ffeeddccbbaa99887766554433221100"]]) {
  const s = screen({ ...DETECT, "padspan_ha/irk_validate": { matched_count: 2, matched_addresses: [], rpa_count: 3 } });
  const { root } = s.draw();
  const btn = (t) => root.querySelectorAll("button").find(b => b.textContent === t);
  btn("Auto-detect IRKs").click();
  await wait(12);
  const inputs = root.querySelectorAll("input");
  const keyBox = inputs.find(i => (i.attributes.placeholder || "").startsWith("IRK (hex, base64"));
  inputs.find(i => (i.attributes.placeholder || "").startsWith("Device name")).value = "Jordan's iPhone";
  if (edit) keyBox.value = edit;
  if (test) { btn("Test only").click(); await wait(12); }
  btn("Add & validate").click();
  await wait(12);
  const add = s.calls.find(c => c[0] === "padspan_ha/irk_add");
  const tested = !test || s.calls.some(c => c[0] === "padspan_ha/irk_validate");
  check(`marker: the IRK Manager, ${label}`, !!add && tested && add[1].irk_hex === (edit || KEY)
    && (edit ? !("via" in add[1]) : add[1].via === "irk_capture"), add);
}

// ── The IRK Manager's Auto-detect ───────────────────────────────────────────
{
  const s = screen(DETECT);
  const { root } = s.draw();
  const btn = root.querySelectorAll("button").find(b => b.textContent === "Auto-detect IRKs");
  btn.click();
  await wait(12);
  check("manager: a board's key is never saved under the board's name", !s.calls.some(c => c[0] === "padspan_ha/irk_add"), s.calls.map(c => c[0]));
  const box = root.querySelectorAll("input").find(i => (i.attributes.placeholder || "").startsWith("IRK (hex, base64"));
  check("manager: it goes in the box, to be named", !!box && box.value === KEY && /type the name of the iPhone or watch/.test(root.textContent), box && box.value);
}

// ── The IRK Capture tool card ───────────────────────────────────────────────
{
  const s = screen({});
  s.state.btTab = "esphome_configs";
  const t = BT.render(s.ctx).textContent;
  check("card: for iPhones and Apple Watches, not Android phones", /For iPhones and Apple Watches\. Not for Android phones/.test(t) && !/Android \(keyboard profile\)/.test(t));
}

console.log(JSON.stringify({ cases, failures }));
