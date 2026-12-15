// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// "Tighten PadSpan's guesses" on the robovac card (views/robovac_tighten.js,
// drawn by views/robovac_beacon.js), RUN through the real card
// (views/robovac_card.js) against a fake Home Assistant connection: both
// switches off and on, every room's words, the effect said only from enough
// readings, Go back and its refusal in words, Undo, the status read once per
// rev, and German.
//
// usage: robovac_tighten.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_tighten.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
globalThis.CustomEvent = class { constructor(type, o) { this.type = type; Object.assign(this, o || {}); } };

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};
let NOW = Date.UTC(2026, 10, 29, 18, 0, 0);
Date.now = () => NOW;

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const RC = await import(pathToFileURL(join(WWW, "views", "robovac_card.js")).href);
const TG = await import(pathToFileURL(join(WWW, "views", "robovac_tighten.js")).href);
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const sheet = () => all(document.body, "div").find(d => d.className === "ps-robovac-card");
const btn = (label) => all(sheet(), "button").find(b => b.textContent === label);
const byKey = (key) => all(sheet(), "button").find(b => b.attributes && b.attributes["data-robovac"] === key)
  || all(sheet(), "div").find(b => b.attributes && b.attributes["data-robovac"] === key);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); for (let i = 0; i < 4; i++) await tick(); };
const text = () => sheet().textContent;
const block = () => byKey("tighten");

const D = FIX("status_dreame");
const BEACON = FIX("beacon/beacon_docked");
const LIM = { readings: 4, spots: 3, outings: 2, heldout: 3, max_shift_m: 2.5, agree_m: 1.0, close_m: 0.5 };
const room = (r) => ({ floor_id: "main", readings: 6, spots: 5, outings: 2, need: null, dx: null, dy: null, shift_m: null,
  offset_m: null, spread_m: null, capped: false, err_m: 2.4, effect: null, new: 0, ...r });
const ROOMS = [
  room({ room: "Hall", status: "applied", dx: -2.4, dy: 0, shift_m: 2.4, offset_m: 2.4, spread_m: 0.1,
    effect: { n: 4, without_m: 2.45, with_m: 0.1, gain_m: 2.35, room_without: 0, room_with: 4 }, new: 4 }),
  room({ room: "Office", status: "applied", shift_m: 2.5, capped: true, new: 1 }),
  room({ room: "Kitchen", status: "waiting", readings: 3, spots: 3, outings: 1, need: { readings: 1, spots: 0, outings: 1 } }),
  room({ room: "Pantry", status: "disagree" }),
  room({ room: "Den", status: "close" }),
  room({ room: "Loft", status: "held_back" }),
];
const ST = (o = {}) => ({ tighten: false, room_floor: false, can: true, live: false, active: 2, made: 1796000000,
  batches: [{ v: 1, used: 6, applied: 1, rolled_back: false }, { v: 2, used: 9, applied: 2, rolled_back: false }],
  can_rollback: true, archived: 0, rooms: ROOMS, all: { n: 5, without_m: 2.4, with_m: 0.3, gain_m: 2.1, room_without: 0, room_with: 5 },
  new: 5, limits: LIM, ...o });

function fakeHass(answers) {
  const sent = [];
  return {
    sent,
    user: { is_admin: true },
    callWS: async (msg) => {
      sent.push(msg);
      const a = answers[msg.type.replace("padspan_ha/", "")];
      const v = typeof a === "function" ? a(msg) : a;
      if (v instanceof Error) throw v;
      return v === undefined ? { ok: true } : v;
    },
  };
}
async function open(answers = {}, beacon = BEACON) {
  RC.closeRobovacCard();
  const hass = fakeHass({ vacuum_robot_status: { ...D, beacon }, robot_beacon_results: FIX("beacon/beacon_results"),
    robot_tighten_status: ST(), ...answers });
  const toasts = [];
  RC.openRobovacCard({ hass, toast: (m, bad) => toasts.push([m, !!bad]) }, { lines: [] });
  for (let i = 0; i < 6; i++) await tick();
  return { hass, toasts };
}
const sentOf = (h, type) => h.sent.filter(m => m.type === `padspan_ha/${type}`);

// Drawn at the end of the program's block, both switches off, every room in its words, the effect from enough readings.
{
  const { hass } = await open();
  const tx = text();
  const b = block();
  check("drawn", b && tx.indexOf("Tighten PadSpan's guesses") > tx.indexOf("Download the readings"), tx);
  check("drawn", tx.includes("Your calibration points are never changed, and Undo puts everything back."), tx);
  const fl = byKey("tighten-floor"), on = byKey("tighten-on");
  check("drawn", fl && on && fl.textContent === "Decide the room's floor on its own" && on.textContent === "Correct guesses room by room"
    && fl.attributes.role === "switch" && fl.attributes["aria-checked"] === "false" && on.attributes["aria-checked"] === "false", [fl && fl.attributes, on && on.attributes]);
  check("drawn", tx.includes("at most 2.5 m") && tx.includes("not only the robovac's tag"), tx);
  check("effect", tx.includes("On 5 readings they had not seen, PadSpan's guesses got 2.1 m closer (typical error 2.4 m, corrected 0.3 m)."), tx);
  check("rooms", tx.includes("Hall: readings 6 · spots 5 · cleans 2. Guesses here are moved 2.4 m toward where the robovac really was. On 4 readings it had not seen: 2.4 m closer."), tx);
  check("rooms", tx.includes("Office: readings 6 · spots 5 · cleans 2. Guesses here are moved 2.5 m (capped) toward where the robovac really was. Its effect shows after 3 new readings here (1 so far)."), tx);
  check("rooms", tx.includes("Kitchen: readings 3 · spots 3 · cleans 1. Waiting: a correction needs 4 readings from 3 spots over 2 cleans."), tx);
  check("rooms", tx.includes("Pantry: readings 6 · spots 5 · cleans 2. Not corrected: the readings do not agree on one offset."), tx);
  check("rooms", tx.includes("Den: readings 6 · spots 5 · cleans 2. Not corrected: its guesses are already within 0.5 m."), tx);
  check("rooms", tx.includes("Loft: readings 6 · spots 5 · cleans 2. Held back: on new readings its correction made the guesses worse."), tx);
  check("rooms", all(b, "div").filter(d => d.attributes && d.attributes["data-room-status"]).length === 6, null);
  check("drawn", tx.includes("Corrections version 2") && btn("Go back to the previous corrections") && btn("Undo"), tx);
  // Read once, with nothing but its type.
  check("reread", sentOf(hass, "robot_tighten_status").length === 1 && Object.keys(sentOf(hass, "robot_tighten_status")[0]).join() === "type", hass.sent);
}

// The switches send their one key and the card draws the status they answer.
{
  const { hass } = await open({ robot_tighten_set: (m) => ST({ tighten: !!m.tighten, room_floor: !!m.room_floor, live: !!m.tighten }) });
  await press(byKey("tighten-on"));
  const s1 = sentOf(hass, "robot_tighten_set");
  check("switch", s1.length === 1 && s1[0].tighten === true && Object.keys(s1[0]).join() === "type,tighten", s1);
  check("switch", byKey("tighten-on").attributes["aria-checked"] === "true" && byKey("tighten-floor").attributes["aria-checked"] === "false", null);
  await press(byKey("tighten-floor"));
  const s2 = sentOf(hass, "robot_tighten_set");
  check("floor-switch", s2.length === 2 && s2[1].room_floor === true && Object.keys(s2[1]).join() === "type,room_floor", s2);
  // The status is not read again for a redraw (only when rev changes, at most once a minute).
  check("reread", sentOf(hass, "robot_tighten_status").length === 1, sentOf(hass, "robot_tighten_status").length);
}

// Go back and Undo; a refusal said in words.
{
  const { hass, toasts } = await open({ robot_tighten_rollback: ST({ active: 1, can_rollback: false }),
    robot_tighten_undo: ST({ active: null, batches: [], rooms: [], all: null, can_rollback: false, archived: 1 }) });
  await press(btn("Go back to the previous corrections"));
  check("rollback", sentOf(hass, "robot_tighten_rollback").length === 1 && toasts.some(([m]) => m === "The previous corrections are back in use")
    && text().includes("Corrections version 1") && !btn("Go back to the previous corrections"), { toasts, t: text() });
  await press(btn("Undo"));
  check("undo", sentOf(hass, "robot_tighten_undo").length === 1 && toasts.some(([m]) => m === "Both are off and the corrections are put away")
    && text().includes("No readings to correct from yet: they come with the robovac's cleans.") && !btn("Undo"), { toasts, t: text() });
  const e = Object.assign(new Error("There are no earlier corrections to go back to"), { code: "nothing_to_roll_back" });
  const r2 = await open({ robot_tighten_rollback: e });
  await press(btn("Go back to the previous corrections"));
  check("rollback", r2.toasts.some(([m, bad]) => bad && m === "There are no earlier corrections to go back to."), r2.toasts);
}

// Not enough new readings: said so, never a number made up; the add-on missing; corrections on but none to use.
{
  await open({ robot_tighten_status: ST({ all: null, new: 1 }) });
  const tx = text();
  check("not-enough", tx.includes("Not enough new readings yet to say what the corrections do: 1 of 3.") && !tx.includes("closer (typical"), tx);
  await open({ robot_tighten_status: ST({ can: false, rooms: [], all: null, batches: [], active: null, can_rollback: false }) });
  check("not-enough", text().includes("Correcting guesses room by room needs the Robot vacuum add-on.") && !btn("Undo") && !btn("Go back to the previous corrections"), text());
  await open({ robot_tighten_status: ST({ tighten: true, live: false, rooms: [ROOMS[2]], all: null }) });
  check("not-enough", text().includes("No room has a correction to use yet, so nothing is moved."), text());
  await open({ robot_tighten_status: ST({ all: { n: 4, without_m: 1.0, with_m: 1.6, gain_m: -0.6, room_without: 2, room_with: 1 } }) });
  check("not-enough", text().includes("On 4 readings they had not seen, PadSpan's guesses got 0.6 m further off (typical error 1 m, corrected 1.6 m)."), text());
}

// Only for an administrator's program block; nothing on a card with no beacon block.
{
  const { hass } = await open({}, null);
  check("no-block", !block() && sentOf(hass, "robot_tighten_status").length === 0, null);
}

// In German.
{
  const lang = await I.useLanguage({ language: "de" }, ["aboard2", "robot"]);
  await open();
  const de = text();
  check("german", lang === "de" && de.includes("PadSpans Schätzungen schärfen") && byKey("tighten-on").textContent === "Schätzungen Raum für Raum korrigieren"
    && byKey("tighten-floor").textContent === "Das Stockwerk des Raums für sich bestimmen" && btn("Rückgängig") && btn("Zu den vorigen Korrekturen zurück")
    && de.includes("Bei 4 Messungen, die sie nicht kannte: 2.4 m näher.") && de.includes("Wartet: eine Korrektur braucht 4 Messungen von 3 Stellen aus 2 Reinigungen."), de);
  check("german", !de.includes("Tighten PadSpan") && !de.includes("Guesses here"), de);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["aboard2", "robot"]);
}

// The room line on its own (the module's export).
check("rooms", TG.roomLine(ROOMS[0], LIM).startsWith("Hall: readings 6"), TG.roomLine(ROOMS[0], LIM));

RC.closeRobovacCard();
console.log(JSON.stringify({ cases, failures }));
