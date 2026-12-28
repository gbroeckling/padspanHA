// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// "Who's where now" (views/whos_where.js), run for real: what a house's
// scanners give it, who is in which room from a snapshot, phones Home
// Assistant knows that no one tracks yet, and the card itself (built,
// Track pressed, kept current by its updater, gone in Sample mode).
//
// usage: whos_where.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

// The shim queues timers; a real tick lets the card's promises settle.
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));

const WWW = process.argv[2];
if (!WWW) { console.error("usage: whos_where.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const WW = await import(pathToFileURL(join(WWW, "views", "whos_where.js")).href);
const { errorText, refusedRead } = await import(pathToFileURL(join(WWW, "views", "ui_error.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

// ── the scanners and what they give ──────────────────────────────────────────
const radio = (source, area, name) => ({ source, name: name || source, area_name: area });
const snapOf = (radios, objects) => ({ ble: { radios }, objects: { list: objects } });

const sc = WW.scannersOf(snapOf([radio("AA", "Kitchen", "Kitchen proxy"), radio("BB", "", "Hall proxy"), radio("", "Den"), null, radio("CC", "unknown")], []));
check("scannersOf keeps real scanners, an area only when it is one", sc.length === 3 && sc[0].area === "Kitchen" && sc[1].area === "" && sc[2].area === "", sc);
check("scannersOf copes with no snapshot", WW.scannersOf(null).length === 0 && WW.scannersOf({}).length === 0);

const line = (radios) => WW.scannerLine(WW.scannersOf(snapOf(radios, [])));
// The person-facing word is "receiver" now (review 2026-11-11, C7): the texts below changed from "scanner" with it.
check("no scanner: how to get one", line([]).tone === "none" && /No Bluetooth receivers found yet/.test(line([]).text));
check("no area anywhere: home or away, not rooms", line([radio("AA", ""), radio("BB", "")]).tone === "warn" && /None of your 2 receivers has/.test(line([radio("AA", ""), radio("BB", "")]).text));
check("one scanner, no area", /^Your receiver has no Home Assistant area yet, so PadSpan can tell home from away but not rooms/.test(line([radio("AA", "")]).text), line([radio("AA", "")]).text);
check("one room: home or away", /cover one room|covers one room/.test(line([radio("AA", "Kitchen")]).text) && /home or away/.test(line([radio("AA", "Kitchen")]).text));
check("two scanners in one room: still one room", /2 receivers cover one room/.test(line([radio("AA", "Kitchen"), radio("BB", "Kitchen")]).text));
const three = line([radio("AA", "Kitchen"), radio("BB", "Den"), radio("CC", "Hall")]);
check("rooms: nearest scanner, and what three placed add", three.tone === "ok" && /3 receivers cover 3 rooms/.test(three.text) && /three or more placed on a floor plan/.test(three.text), three);

// ── who is where ─────────────────────────────────────────────────────────────
const objects = [
  { kind: "private_ble", key: "irk:aa", canonical_id: "irk:aa", private_ble_name: "Anna's iPhone", room: "Kitchen", age_s: 2 },     // known to HA, not tracked: Track
  { kind: "private_ble", key: "irk:bb", canonical_id: "irk:bb", private_ble_name: "Alex's iPhone", user_label: "Alex", room: "Den", age_s: 2 },
  { kind: "ble", address: "11:11", name: "Keys", identified: true, room: "Kitchen", age_s: 3 },
  { kind: "ble", address: "22:22", room: "Kitchen", age_s: 1 },             // a stranger: counted, not named
  { kind: "ble", address: "33:33", room: "Kitchen", age_s: 1 },
  { kind: "ble", address: "44:44", user_label: "Old tag", room: "Den", age_s: 9999 },     // away
  { kind: "ble", address: "55:55", user_label: "Ghost", room: "Den", _stale: true },
  { kind: "ble", address: "66:66", room: "Garage", age_s: 1 },              // a room with no scanner of its own
  { kind: "entity", address: "11:11", user_label: "Keys tracker", room: "Kitchen" },     // the radio stands for it
  { kind: "ble", address: "AA", user_label: "the Kitchen proxy itself", room: "Kitchen" },
  { kind: "ble", address: "77:77", name: "Followed thing", room: "Hall", age_s: 1 },     // followed only
  { kind: "ble", address: "88:88", room: "unknown", age_s: 1 },
];
const opts = { followed: (o) => o.address === "77:77", away: (o) => (o.age_s || 0) > 300, isScanner: (o) => o.address === "AA" };
const radios = [radio("AA", "Kitchen"), radio("BB", "Den"), radio("CC", "Hall"), radio("DD", "Office")];
const rows = WW.whoIsWhere(snapOf(radios, objects), WW.scannersOf(snapOf(radios, [])), opts);
const byRoom = Object.fromEntries(rows.map(r => [r.room, r]));
check("every scanner room is listed, empty ones too", ["Kitchen", "Den", "Hall", "Office"].every(r => byRoom[r]), rows.map(r => r.room));
check("scanner rooms first, then others", rows.map(r => r.room).join(",") === "Den,Hall,Kitchen,Office,Garage", rows.map(r => r.room));
const k = byRoom.Kitchen;
check("Kitchen: Anna to track, Keys known, two strangers counted", k && k.people.length === 2 && k.others === 2
  && k.people[0].name === "Anna's iPhone" && k.people[0].track === true && k.people[0].key === "irk:aa"
  && k.people[1].name === "Keys" && k.people[1].track === false, k);
check("a labelled phone is known, not offered again", byRoom.Den.people.length === 1 && byRoom.Den.people[0].name === "Alex" && !byRoom.Den.people[0].track, byRoom.Den);
check("away, stale and the scanner itself are left out", byRoom.Den.others === 0 && !rows.some(r => r.people.some(p => /Old tag|Ghost|proxy itself/.test(p.name))));
check("an entity a radio stands for is counted once", k.people.filter(p => p.name.startsWith("Keys")).length === 1);
check("followed counts as known", byRoom.Hall.people.length === 1 && byRoom.Hall.people[0].name === "Followed thing");
check("a room with no scanner still shows who is there", byRoom.Garage && byRoom.Garage.others === 1);
check("not a room: left out", !rows.some(r => r.room === "unknown"));

// ── after review: the panel's followed test, phones with no room ─────────────
check("followed by its bare address, as the Follow buttons store it",
  WW.followedObj({ kind: "ble", key: "ble:AA:BB", address: "AA:BB" }, (k) => k === "AA:BB")
  && WW.followedObj({ kind: "entity", entity_id: "device_tracker.x" }, (k) => k === "device_tracker.x")
  && !WW.followedObj({ kind: "ble", key: "ble:CC" }, (k) => k === "AA:BB"));
const noArea = [
  { kind: "private_ble", key: "irk:ff", canonical_id: "irk:ff", private_ble_name: "Robin's iPhone", room: "unknown", age_s: 1 },
  { kind: "ble", address: "12:12", user_label: "Bag", room: "", age_s: 1 },
  { kind: "ble", address: "13:13", room: "unknown", age_s: 1 },               // a stranger with no room: not shown
];
const nrRows = WW.whoIsWhere(snapOf([radio("AA", "")], noArea), WW.scannersOf(snapOf([radio("AA", "")], [])), {});
const last = nrRows[nrRows.length - 1];
check("heard with no room: its own last row, with Track", last && last.room === "" && last.people.length === 2
  && last.people.some(p => p.name === "Robin's iPhone" && p.track) && last.people.some(p => p.name === "Bag" && !p.track) && last.others === 0, nrRows);
check("no such row when there's nobody in it", !WW.whoIsWhere(snapOf(radios, objects), WW.scannersOf(snapOf(radios, [])), opts).some(r => r.room === ""));

// ── phones Home Assistant knows, not heard now ───────────────────────────────
const devices = [
  { name: "Anna's iPhone", canonical_id: "irk:aa", source: "private_ble_device" },      // heard: on the room list instead
  { name: "Alex's iPhone", canonical_id: "irk:bb", source: "private_ble_device" },     // labelled
  { name: "Jordan's Watch", canonical_id: "irk:cc", source: "private_ble_device" },     // not heard, not tracked: offered
  { name: "Bob's Pixel", canonical_id: "irk:dd", source: "settings" },                   // PadSpan's own IRK list, not HA's
  { name: "Followed", canonical_id: "irk:ee", source: "private_ble_device" },          // followed
];
const nh = WW.phonesNotHeard(devices, { "IRK:BB": "Alex" }, ["irk:aa"], (key) => key === "irk:ee");
check("not heard: only Jordan's Watch", nh.length === 1 && nh[0].name === "Jordan's Watch" && nh[0].key === "irk:cc", nh);
check("not heard copes with nothing", WW.phonesNotHeard(null, null, null).length === 0);

// ── the card ─────────────────────────────────────────────────────────────────
const el = (tag, attrs = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [a, v] of Object.entries(attrs || {})) {
    if (a === "class") n.className = v; else if (a === "style") n.style.cssText = v; else n.setAttribute(a, v);
  }
  for (const c of [].concat(kids)) { if (c == null) continue; n.appendChild(typeof c === "string" ? document.createTextNode(c) : c); }
  return n;
};
const calls = [];
const followed = new Set();
const toasts = [];
const SET_UP = { config: { components: ["http", "padspan_ha"] } };
const mkCtx = (mode, snap) => ({
  // refusedRead as panel.js hands it to every view (ctx.helpers, its one copy of ui_error.js), with a PadSpan set up.
  helpers: { el, isAway: (o, t) => (o.age_s || 0) > t, awayTimeoutS: () => 300, isScanner: opts.isScanner, errorText,
             refusedRead: (e) => refusedRead(e, SET_UP) },
  state: { dataMode: mode, live: { snapshot: snap }, settings: {}, maps: { list: [] } },
  actions: {
    followedHas: (a) => followed.has(String(a).toUpperCase()),
    followedToggle: (a) => { const u = String(a).toUpperCase(); if (followed.has(u)) followed.delete(u); else followed.add(u); },
    wsCall: async (type, data) => {
      calls.push([type, data]);
      if (type === "padspan_ha/private_ble_status") return { devices };
      if (type === "padspan_ha/object_label_list") return { labels: { "IRK:BB": "Alex" } };
      return {};
    },
    renderRooms: () => calls.push(["renderRooms"]),
    setDataMode: (m) => calls.push(["setDataMode", m]),
    showView: (v) => calls.push(["showView", v]),
  },
  toast: (m, err) => toasts.push([m, !!err]),
});

check("no card in Sample mode", WW.whosWhereCard(mkCtx("sample", snapOf(radios, objects))) === null);
check("no card before the first snapshot", WW.whosWhereCard(mkCtx("live", null)) === null);

followed.add("IRK:EE");          // as in phonesNotHeard above: a followed phone isn't offered
const ctx = mkCtx("live", snapOf(radios, objects));
const card = WW.whosWhereCard(ctx);
document.body.appendChild(card);
const text = () => card.textContent;
check("the card names rooms and people", /Who's where now/.test(text()) && /Kitchen/.test(text()) && /Anna's iPhone/.test(text()) && /2 other Bluetooth devices/.test(text()), text());
check("it carries its own updater, for the poll to find on screen", typeof card._padspanPoll === "function" && card.hasAttribute("data-padspan-poll")
  && ctx.state._whosWhereUpdate === undefined);
await tick();
await tick();
check("it asked Home Assistant's phones and PadSpan's labels once", calls.filter(c => c[0] === "padspan_ha/private_ble_status").length === 1
  && calls.filter(c => c[0] === "padspan_ha/object_label_list").length === 1, calls);
check("a known phone not heard now is offered", /Not heard right now/.test(text()) && /Jordan's Watch/.test(text()), text());

// Track Anna.
const trackBtns = [...card.querySelectorAll("button")].filter(b => b.textContent === "Track");
check("a Track button per phone to track", trackBtns.length === 2, trackBtns.length);
trackBtns[0].click();
await tick();
const labelCall = calls.find(c => c[0] === "padspan_ha/object_label_set");
check("Track names it under its key", labelCall && labelCall[1].address === "irk:aa" && labelCall[1].label === "Anna's iPhone", labelCall);
check("Track follows it", followed.has("IRK:AA"));
check("Track says what it did", toasts.some(([m, e]) => !e && /Tracking Anna's iPhone/.test(m)), toasts);

// Nothing changed: the updater leaves the buttons where they are.
card._padspanPoll();            // takes in the Track above
const rowOf = () => [...card.querySelectorAll("div")].find(d => d.firstChild && d.firstChild.textContent === "Kitchen");
const sameRow = rowOf();
card._padspanPoll();
check("an unchanged house is not redrawn", !!sameRow && rowOf() === sameRow);

// The updater redraws from the newest snapshot.
ctx.state.live.snapshot = snapOf(radios, [{ kind: "ble", address: "99:99", user_label: "Dog", room: "Office", age_s: 1 }]);
card._padspanPoll();
check("the updater shows the new snapshot", /Dog/.test(text()) && !/Anna's iPhone<|2 other Bluetooth devices/.test(text()), text());

// Footer buttons.
const btn = (label) => [...card.querySelectorAll("button")].find(b => b.textContent === label);
btn("Preview a finished house").click();
check("Preview switches to the demo house", calls.some(c => c[0] === "setDataMode" && c[1] === "sample"));
btn("Make it a map").click();
check("Make it a map opens the guided Setup", calls.some(c => c[0] === "showView" && c[1] === "setup"));

// A Track that fails says so and can be pressed again (Anna not followed yet here).
followed.clear();
const bad = mkCtx("live", snapOf(radios, objects));
bad.actions.wsCall = async (type) => {
  if (type === "padspan_ha/object_label_set") throw new Error("unauthorized");
  return type === "padspan_ha/object_label_list" ? { labels: {} } : {};
};
const card2 = WW.whosWhereCard(bad);
document.body.appendChild(card2);
await tick();
await tick();
const b2 = [...card2.querySelectorAll("button")].find(b => b.textContent === "Track");
b2.click();
await tick();
check("a failed Track says why and comes back", toasts.some(([m, e]) => e && /unauthorized/.test(m)) && b2.textContent === "Track" && !b2.disabled);

// Detached: the updater does nothing (the shim has no isConnected; views treat only false as gone).
card.isConnected = false;
const before = text();
ctx.state.live.snapshot = snapOf(radios, [{ kind: "ble", address: "99:98", user_label: "Cat", room: "Office", age_s: 1 }]);
card._padspanPoll();
check("a detached card is left alone", text() === before);

// Counts change in place: the Track buttons stay.
followed.clear();
const ctx4 = mkCtx("live", snapOf(radios, objects));
const card4 = WW.whosWhereCard(ctx4);
document.body.appendChild(card4);
await tick();
await tick();
const btn4 = [...card4.querySelectorAll("button")].find(b => b.textContent === "Track");
const more = objects.concat([{ kind: "ble", address: "34:34", room: "Kitchen", age_s: 1 }]);
ctx4.state.live.snapshot = snapOf(radios, more);
card4._padspanPoll();
check("a new stranger updates the count and keeps the buttons",
  [...card4.querySelectorAll("button")].includes(btn4) && /3 other Bluetooth devices/.test(card4.textContent), card4.textContent);

// Enhanced security, someone who isn't an administrator: no Track, and why.
const ctx5 = mkCtx("live", snapOf(radios, objects));
ctx5.state.settings = { enhanced_security: true };
ctx5.hass = { user: { is_admin: false } };
const card5 = WW.whosWhereCard(ctx5);
check("no Track for a non-admin under Enhanced security, and the reason",
  ![...card5.querySelectorAll("button")].some(b => b.textContent === "Track") && /an administrator can track/.test(card5.textContent), card5.textContent);
const ctx6 = mkCtx("live", snapOf(radios, objects));
ctx6.state.settings = { enhanced_security: true };
ctx6.hass = { user: { is_admin: true } };
const card6 = WW.whosWhereCard(ctx6);
await tick();
await tick();
check("an administrator still has Track", [...card6.querySelectorAll("button")].some(b => b.textContent === "Track"));

// A phone the snapshot still holds but shows as away is "not heard right now".
followed.clear();
const awayPhone = [{ kind: "private_ble", key: "irk:cc", canonical_id: "irk:cc", private_ble_name: "Jordan's Watch", room: "Den", age_s: 9999 }];
const ctx7 = mkCtx("live", snapOf(radios, awayPhone));
const card7 = WW.whosWhereCard(ctx7);
document.body.appendChild(card7);
await tick();
await tick();
check("an away phone still in the snapshot is listed as not heard", /Not heard right now/.test(card7.textContent) && /Jordan's Watch/.test(card7.textContent), card7.textContent);

// Names are text, never markup.
const ctx3 = mkCtx("live", snapOf(radios, [{ kind: "ble", address: "x", user_label: "<img src=x onerror=alert(1)>", room: "Kitchen", age_s: 1 }]));
const card3 = WW.whosWhereCard(ctx3);
check("names stay text", !card3.querySelector("img") && /<img src=x/.test(card3.textContent));

// ── 2026-11-21: a receiver's room, picked where the card says it has none (views/receiver_room.js) ─────────────
const RR = await import(pathToFileURL(join(WWW, "views", "receiver_room.js")).href);
const AREAS = ["Bedroom", "Den", "Garden", "Hall", "Kitchen", "Living Room", "Office"];
const g = (name, source) => RR.guessArea({ name, source: source || "" }, AREAS);
check("guess: a room in the receiver's name, as whole words", g("esp32-kitchen-ble") === "Kitchen" && g("Living Room proxy") === "Living Room"
  && g("living_room_proxy") === "Living Room" && g("livingroom-ble") === "Living Room", [g("esp32-kitchen-ble"), g("livingroom-ble")]);
check("guess: a name that starts or ends with the room", g("kitchenproxy") === "Kitchen" && g("proxyoffice") === "Office", g("kitchenproxy"));
check("guess: never part of another word (garden is not Den), the longest room first", g("garden_proxy") === "Garden"
  && RR.guessArea({ name: "garden_proxy" }, ["Den"]) === "" && RR.guessArea({ name: "master bedroom" }, ["Bed", "Bedroom"]) === "Bedroom", g("garden_proxy"));
check("guess: nothing to go on, no guess", g("BT-Proxy 3") === "" && RR.guessArea(null, AREAS) === "" && RR.guessArea({ name: "x" }, null) === "");
check("guess: from the display name too, accents aside", RR.guessArea({ name: "esp-a1b2", display_name: "Küche Proxy" }, ["Küche"]) === "Küche");
{
  RR._resetRooms();
  followed.clear();
  const set = [];
  const sr = [radio("AA", "Kitchen", "Kitchen proxy"), { source: "BB:01", name: "esp32-office", area_name: "", device_id: "dev-office" }, radio("CC", "", "BT-Proxy 3")];
  const sn = { ...snapOf(sr, []), rooms_discovered: AREAS };
  const cx = mkCtx("live", sn);
  cx.hass = { user: { is_admin: true } };
  cx.actions.radioAreaSet = async (p) => { set.push(p); };
  cx.actions.refreshSnapshot = async () => { set.push("refresh"); };
  const c = WW.whosWhereCard(cx);
  document.body.appendChild(c);
  const rows = [...c.querySelectorAll("[data-receiver-room]")].filter(n => n.getAttribute("data-receiver-room") !== "list");
  const pick = (src) => c.querySelector(`[data-receiver-room-pick="${src}"]`);
  check("card: a room to pick for each receiver with none, under the line that names them", rows.map(n => n.getAttribute("data-receiver-room")).join() === "BB:01,CC"
    && /no Home Assistant area yet/.test(c.textContent), [rows.map(n => n.getAttribute("data-receiver-room")), c.textContent.slice(0, 300)]);
  check("card: its name's room chosen, said so; no guess, nothing chosen", pick("BB:01").value === "Office" && /Chosen from its name/.test(rows[0].textContent)
    && pick("CC").value === "" && c.querySelector('[data-receiver-room-set="CC"]').disabled, [pick("BB:01").value, pick("CC").value]);
  c.querySelector('[data-receiver-room-set="BB:01"]').click();
  await tick(); await tick();
  check("card: Set room writes the receiver's Home Assistant area (its device), reads the snapshot again, says so",
    JSON.stringify(set) === JSON.stringify([{ area_name: "Office", device_id: "dev-office" }, "refresh"])
    && /Room set: Office/.test(c.textContent) && toasts.some(([m]) => m === "esp32-office is in Office now."), [set, c.textContent.slice(0, 700)]);
  const p2 = pick("CC");
  p2.value = "Hall"; p2.dispatchEvent(new Event("change"));
  cx.state.live.snapshot = { ...sn, objects: { list: [{ kind: "ble", address: "99:01", user_label: "Dog", room: "Kitchen", age_s: 1 }] } };
  c._padspanPoll();
  check("card: someone moving rooms doesn't redraw the pickers under the pointer", pick("CC") === p2 && p2.value === "Hall" && /Dog/.test(c.textContent));
  cx.actions.radioAreaSet = async () => { throw new Error("This radio's name matches more than one HA device (a, b). Rename them so none is contained in another, then try again."); };
  c.querySelector('[data-receiver-room-set="CC"]').click();
  await tick(); await tick();
  check("card: the server's refusal in its own words, and the row can try again", /matches more than one HA device/.test(c.textContent)
    && !c.querySelector('[data-receiver-room-set="CC"]').disabled, c.textContent.slice(-300));
  const cy = mkCtx("live", sn);
  cy.state.settings = { enhanced_security: true }; cy.hass = { user: { is_admin: false } };
  cy.actions.radioAreaSet = async () => {};
  // The owner's standing rule: Assign (radio_area_set) stays open to everyone, Enhanced security or not.
  check("card: anyone can pick a receiver's room, as with Assign (Enhanced security, not an administrator)", !!WW.whosWhereCard(cy).querySelector("[data-receiver-room-pick]"));
  const cw = mkCtx("live", sn);
  cw.state.kioskMode = true; cw.actions.radioAreaSet = async () => {};
  check("card: never on a wall screen", !WW.whosWhereCard(cw).querySelector("[data-receiver-room-pick]"));
  const cz = mkCtx("live", { ...snapOf(sr, []), rooms_discovered: [] });
  cz.actions.radioAreaSet = async () => {};
  const nz = WW.whosWhereCard(cz);
  check("card: no Home Assistant areas yet: says where to add them", !!nz.querySelector('[data-receiver-room="no-areas"]') && /Areas, labels & zones/.test(nz.textContent));
  RR._resetRooms();
}

// ── 2026-12-26: PadSpan's names not loaded yet (a start): nothing offered, nothing written from a non-answer ────────
// object_label_list refuses not_ready while they load (ws_common.loaded_or_refuse). Its blank answer had shown every
// phone the owner named as one nobody tracks, and Track wrote Home Assistant's name over the owner's.
{
  // ui_error.js refusedRead, the one rule this read and the alerts' keep: the server names the state, the page keeps
  // no clock. No answer (a lost connection) or not_ready: not read yet, read again in 5 s, however long it lasts.
  // not_loaded (the start ended without the store) or any other error: failing, in the server's words, every minute.
  const LOST = { type: "result", success: false, error: { code: 3, message: "Connection lost" } };
  const MSG = "PadSpan hasn't finished loading. Try again in a minute.";
  const FAILED = "PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look for PadSpan in its log.";
  const R = (e) => JSON.stringify(refusedRead(e));
  check("refusedRead: no answer, or not_ready, is not read yet, read again in 5 s",
    [LOST, 3, { code: "not_ready", message: MSG }].every(e => R(e) === JSON.stringify({ failed: null, againMs: 5000 })),
    [LOST, 3].map(R));
  // Home Assistant answers before PadSpan has registered its commands, in the first seconds after a restart: not
  // read yet, never "could not be read". And a browser's own error with a number code is not a lost connection.
  // unknown_command: not read yet only while PadSpan is not set up (padspan_ha not yet in hass.config.components:
  // its commands are not registered yet after a restart). Once it is set up and the command is still unknown, the
  // page and the PadSpan running don't match: failing, in words that say what to do, and no read every 5 s for ever.
  const UNKNOWN = { code: "unknown_command", message: "Unknown command." };
  const STARTING = { config: { components: ["http", "websocket_api"] } };
  check("refusedRead: unknown_command while PadSpan is not set up yet is not read yet, read again in 5 s",
    [undefined, null, {}, STARTING].every(h => JSON.stringify(refusedRead(UNKNOWN, h)) === JSON.stringify({ failed: null, againMs: 5000 })),
    JSON.stringify(refusedRead(UNKNOWN, STARTING)));
  const known = refusedRead(UNKNOWN, SET_UP);
  check("refusedRead: unknown_command once PadSpan is set up is failing: refresh the page, then restart; every minute",
    known.failed && known.failed.code === "unknown_command" && known.failed.restart === false && known.againMs === 60000
    && /Refresh the page/.test(known.failed.why) && /restart Home Assistant/.test(known.failed.why), JSON.stringify(known));
  const abort = Object.assign(new Error("The operation was aborted."), { name: "AbortError" });
  Object.defineProperty(abort, "code", { value: 20 });
  check("refusedRead: an error of the page's own with a number code is failing, not not read yet",
    refusedRead(abort).failed !== null && refusedRead(abort).againMs === 60000, R(abort));
  check("refusedRead: not_loaded, or any other error, is failing in the server's words, read again every minute",
    R({ code: "not_loaded", message: FAILED }) === JSON.stringify({ failed: { code: "not_loaded", why: errorText({ message: FAILED }), restart: true }, againMs: 60000 })
    && refusedRead({ code: "unknown_error" }).failed.restart === false
    && refusedRead({ code: "unknown_error" }).failed.code === "unknown_error" && refusedRead({ code: "unknown_error" }).againMs === 60000
    && refusedRead(null).failed.code === "" && refusedRead({}).againMs === 60000, R({ code: "not_loaded", message: MSG }));

  followed.clear();
  followed.add("IRK:EE");                           // as above: a followed phone is never offered
  await flush(4);                                   // nothing of the cards above left to run
  let answer = "refuse";
  const sent = [];
  const cr = mkCtx("live", snapOf(radios, objects));
  cr.actions.wsCall = async (type, data) => {
    sent.push([type, data]);
    if (type === "padspan_ha/private_ble_status") return { devices };
    if (type === "padspan_ha/object_label_list") {
      if (answer === "refuse") throw { code: "not_ready", message: "PadSpan hasn't finished loading. Try again in a minute." };
      if (answer === "fail") throw { code: "home_assistant_error", message: "The names file could not be read." };
      if (answer === "not_loaded") throw { code: "not_loaded", message: "PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look for PadSpan in its log." };
      if (answer === "lost") throw LOST;
      return { labels: { "IRK:BB": "Alex", "IRK:AA": "The owner's name for it" } };
    }
    return {};
  };
  const cardR = WW.whosWhereCard(cr);
  document.body.appendChild(cardR);
  await tick(); await tick();
  const tracks = () => [...cardR.querySelectorAll("button")].filter(b => b.textContent === "Track");
  const asked = () => sent.filter(c => c[0] === "padspan_ha/object_label_list").length;
  check("names not loaded: no Track, for a phone heard or not", tracks().length === 0 && /Anna's iPhone/.test(cardR.textContent)
    && !/Jordan's Watch/.test(cardR.textContent), cardR.textContent);
  check("names not loaded: the card says it is reading them", !!cardR.querySelector('[data-names-reading="reading"]')
    && /Reading your device names/.test(cardR.textContent), cardR.textContent);
  cardR._padspanPoll();
  check("names not loaded: nothing written, and no second read before its time", !sent.some(c => c[0] === "padspan_ha/object_label_set")
    && asked() === 1, sent);
  answer = "ok";
  await flush(1);                                   // its 5 s
  await tick(); await tick();
  check("it reads them again by itself, once", asked() === 2, sent);
  const after = tracks();
  check("read: a phone the owner named is not offered though the snapshot has no name for it; one never named is",
    after.length === 1 && after[0].parentNode && /Jordan's Watch/.test(cardR.textContent)
    && !cardR.querySelector("[data-names-reading]"), cardR.textContent);
  after[0].click();
  await tick();
  const set = sent.filter(c => c[0] === "padspan_ha/object_label_set");
  check("a Track then names only the phone it was pressed for", set.length === 1 && set[0][1].address === "irk:cc", set);
  {
    // A read asked for while one is on its way is not lost: the redraw after that Track reads the names again (held
    // here), and a Track answered meanwhile asks once more (as track() does: again over reading). The answer on its
    // way may be from before that Track, so the names are read again once it lands.
    let release = null;
    const held = new Promise(r => { release = r; });
    const cw = mkCtx("live", snapOf(radios, objects));
    cw.state._whosWherePhones = cr.state._whosWherePhones;
    let reads = 0;
    cw.actions.wsCall = async (type, data) => {
      if (type === "padspan_ha/object_label_list") { reads++; if (reads === 1) await held; }
      return cr.actions.wsCall(type, data);
    };
    const cardW = WW.whosWhereCard(cw);
    document.body.appendChild(cardW);
    await tick();
    check("the redraw after a Track reads the names again", reads === 1 && cw.state._whosWherePhones.reading === true, reads);
    cw.state._whosWherePhones = { ...cw.state._whosWherePhones, again: true };   // a Track answered meanwhile
    release();
    await tick(); await tick(); await tick();
    check("a Track answered while the names were on their way reads them once more", reads === 2, reads);
    cardW.remove();
  }

  // Another error: the server's words and the minute, and no read again before it.
  followed.clear();
  followed.add("IRK:EE");
  answer = "fail";
  const cf = mkCtx("live", snapOf(radios, objects));
  cf.actions.wsCall = cr.actions.wsCall;
  const cardF = WW.whosWhereCard(cf);
  document.body.appendChild(cardF);
  await tick(); await tick();
  check("names failing: why, and that it tries again every minute; still no Track",
    !!cardF.querySelector('[data-names-reading="failed"]') && /could not be read: The names file could not be read\./.test(cardF.textContent)
    && /tries again every minute/.test(cardF.textContent) && ![...cardF.querySelectorAll("button")].some(b => b.textContent === "Track"), cardF.textContent);
  const n = asked();
  await flush(1, 5000);
  check("names failing: not asked again within 5 s", asked() === n, sent.length);
  answer = "ok";
  await flush(1);
  await tick(); await tick();
  check("names failing: asked again after the minute, and then offered", asked() === n + 1
    && [...cardF.querySelectorAll("button")].some(b => b.textContent === "Track"), cardF.textContent);

  // The server says its start ended without the names (not_loaded): failing at once, in its words, every minute.
  // No answer at all (the connection lost): not read yet, asked again in 5 s, then failing once the server says so.
  for (const [first, state, ms] of [["not_loaded", "failed", 60000], ["lost", "reading", 5000]]) {
    await flush(4);
    followed.clear();
    followed.add("IRK:EE");
    answer = first;
    const cx = mkCtx("live", snapOf(radios, objects));
    let mine = 0;                                   // this card's reads of the names only
    cx.actions.wsCall = (type, data) => { if (type === "padspan_ha/object_label_list") mine++; return cr.actions.wsCall(type, data); };
    const cardX = WW.whosWhereCard(cx);
    document.body.appendChild(cardX);
    await tick(); await tick();
    const shown = cardX.querySelector("[data-names-reading]");
    const m = mine;
    await flush(1, ms - 1000);
    const early = mine;
    answer = "not_loaded";
    await flush(1);
    await tick(); await tick();
    check(`names ${first}: ${state}, no Track, asked again after ${ms / 1000} s and not before`,
      shown && shown.getAttribute("data-names-reading") === state
      && (state === "failed" ? /could not be read: PadSpan could not load this when Home Assistant started\. Restart Home Assistant/.test(cardX.textContent)
          && !/tries again/.test(cardX.textContent) : /Reading your device names/.test(shown.textContent))
      && ![...cardX.querySelectorAll("button")].some(b => b.textContent === "Track") && early === m && mine === m + 1
      && (first !== "lost" || !!cardX.querySelector('[data-names-reading="failed"]')), [cardX.textContent, m, early, mine]);
  }
}

console.log(JSON.stringify({ cases, failures }));
