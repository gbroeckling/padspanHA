// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Several robot vacuums in one house (robot_fleet.py; views/robovac_fleet.js), RUN: the robot card's tabs and
// requests (robot 1 names none, another its id), Add another robot and Remove this robot under Setup and results
// (never on a wall), the round button's choice (the robot cleaning, else the last used), the Atlas card's tabs and
// reads, each robot on the Atlas under its own name with its own hold, and a house with one robot exactly as before.
//
// usage: robovac_fleet.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install, timerQueue } from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_fleet.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
installStubGL();
globalThis.CustomEvent = class { constructor(type, o) { this.type = type; Object.assign(this, o || {}); } };
const store = {};
globalThis.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); },
  removeItem: (k) => { delete store[k]; } };

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, String(e && e.stack || e)); } };

globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const FL = await import(pathToFileURL(join(WWW, "views", "robovac_fleet.js")).href);
const RC = await import(pathToFileURL(join(WWW, "views", "robovac_card.js")).href);
const RA = await import(pathToFileURL(join(WWW, "views", "robovac_atlas.js")).href);
const TR = await import(pathToFileURL(join(WWW, "views", "live_aboard_tracked.js")).href);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const FIX_MQTT = JSON.parse(readFileSync(new URL("../fixtures/robot/status_mqtt_suggest.json", import.meta.url), "utf-8"));
const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };
const all = (n, out = []) => { for (const c of n.children || []) { out.push(c); all(c, out); } return out; };
const sheet = () => all(document.body).find(d => d.localName === "div" && d.className === "ps-robovac-card");
const buttons = (n) => all(n).filter(c => c.localName === "button");
const btn = (label) => buttons(sheet()).find(b => b.textContent === label);
const tab = (n, id) => buttons(n).find(b => b.getAttribute("data-robot-tab") === id);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await settle(); };

const FLEET = [{ id: "1", name: "MOVA P10", status: "docked" }, { id: "2", name: "Roborock S5 Max", status: "docked" }];
const BASE = {
  robot: { url: "", auth: false, use: "full", applied: null },
  link: { map: true, valetudo: false, on: true, vacuum_entity: "" },
  tag: { address: "AA:BB:CC:DD:EE:FF", receivers: 3, age_s: 1 },
  state: { status: "docked", battery: 87, charging: true }, run: null, runs: [], rooms: ["Kitchen", "Hall"],
};
function fakeHass(status) {
  const sent = [];
  return {
    sent, user: { is_admin: true },
    callWS: async (msg) => {
      sent.push(msg);
      if (msg.type === "padspan_ha/vacuum_robot_status") return typeof status === "function" ? status(msg) : status;
      if (msg.type === "padspan_ha/robot_fleet") return { max: 5, robots: FLEET, choices: [{ entity_id: "vacuum.roomba", name: "Roomba", tier: "card" }] };
      if (msg.type === "padspan_ha/robot_fleet_add") return { ok: true, robot: { id: "3", entity_id: msg.entity_id, url: "", name: "Roomba" } };
      if (msg.type === "padspan_ha/robot_fleet_remove") return { ok: true, max: 5, robots: FLEET.slice(0, 1) };
      return { ok: true };
    },
  };
}
const statusCalls = (h) => h.sent.filter(m => m.type === "padspan_ha/vacuum_robot_status");

await tryCase("helpers", async () => {
  check("helpers", JSON.stringify(FL.withRobot("1", { a: 1 })) === '{"a":1}' && JSON.stringify(FL.withRobot(undefined, {})) === "{}");
  check("helpers", FL.withRobot("3", { a: 1 }).robot === "3");
  check("helpers", FL.chooseRobot([{ id: "1", status: "docked" }, { id: "2", status: "cleaning" }], "1") === "2");
  check("helpers", FL.chooseRobot([{ id: "1", status: "docked" }, { id: "2", status: "docked" }], "2") === "2");
  check("helpers", FL.chooseRobot([{ id: "1", status: "docked" }], "4") === "1" && FL.chooseRobot(null, "2") === "1");
  check("helpers", FL.lastRobot() === "1");
  FL.rememberRobot("2");
  check("helpers", FL.lastRobot() === "2" && store[FL.LAST_KEY] === "2");
  store[FL.LAST_KEY] = "9";
  check("helpers", FL.lastRobot() === "1", "an id no robot can have");
  delete store[FL.LAST_KEY];
});

// One robot: no tabs, no "robot" in any request, nothing written in the browser; "Add another robot" asks nothing
// until pressed.
await tryCase("one-robot", async () => {
  const h = fakeHass(BASE);
  RC.openRobovacCard({ hass: h, toast: () => {} }, { lines: [] });
  await settle();
  check("one-robot", !all(sheet()).some(n => n.getAttribute && n.getAttribute("data-robot-tabs") !== null), "no tabs");
  check("one-robot", h.sent.every(m => !("robot" in m)), h.sent);
  check("one-robot", h.sent.every(m => m.type !== "padspan_ha/robot_fleet"), h.sent.map(m => m.type));
  check("one-robot", !!btn("Add another robovac") && !btn("Remove this robovac"), buttons(sheet()).map(b => b.textContent));
  check("one-robot", !(FL.LAST_KEY in store), store);
  await press(btn("Add another robovac"));
  const asked = h.sent.find(m => m.type === "padspan_ha/robot_fleet");
  check("one-robot", asked && asked.choices === true && !("robot" in asked), h.sent);
  check("one-robot", !!buttons(sheet()).find(b => b.getAttribute("data-robot-add") === "vacuum.roomba"), "the choice");
  await press(buttons(sheet()).find(b => b.getAttribute("data-robot-add") === "vacuum.roomba"));
  const add = h.sent.find(m => m.type === "padspan_ha/robot_fleet_add");
  check("one-robot", add && add.entity_id === "vacuum.roomba" && !("robot" in add), add);
  // Added: the card on the new robot, its requests naming it.
  check("one-robot", statusCalls(h).slice(-1)[0].robot === "3" && store[FL.LAST_KEY] === "3", statusCalls(h));
  RC.closeRobovacCard();
  delete store[FL.LAST_KEY];
});

// Two robots: the tabs, everything below the picked robot's; a tab opens the other robot's card.
await tryCase("tabs", async () => {
  const h = fakeHass((msg) => ({ ...BASE, fleet: FLEET, state: { status: msg.robot === "2" ? "cleaning" : "docked", battery: 50 } }));
  RC.openRobovacCard({ hass: h, toast: () => {} }, { lines: [] });
  await settle();
  const s1 = sheet();
  check("tabs", tab(s1, "1") && tab(s1, "2") && tab(s1, "1").getAttribute("aria-selected") === "true"
    && tab(s1, "2").textContent === "Roborock S5 Max", buttons(s1).map(b => b.textContent));
  check("tabs", statusCalls(h).every(m => !("robot" in m)), "robot 1 names none");
  check("tabs", !btn("Remove this robovac"), "robot 1 is never removed here");
  await press(tab(sheet(), "2"));
  check("tabs", statusCalls(h).slice(-1)[0].robot === "2" && store[FL.LAST_KEY] === "2", statusCalls(h));
  check("tabs", tab(sheet(), "2").getAttribute("aria-selected") === "true" && sheet().textContent.includes("Cleaning"), sheet().textContent.slice(0, 200));
  await press(btn("Pause"));
  const pause = h.sent.find(m => m.type === "padspan_ha/vacuum_robot_control");
  check("tabs", pause && pause.robot === "2" && pause.action === "pause", pause);
  RC.closeRobovacCard();
});

// Remove this robot: asked first in the card's own box; then robot 1's card.
await tryCase("remove", async () => {
  const h = fakeHass({ ...BASE, fleet: FLEET });
  const asks = [];
  let answer = false;
  RC.openRobovacCard({ hass: h, toast: () => {}, ask: async (q, yes) => { asks.push([q, yes]); return answer; } }, { lines: [], robot: "2" });
  await settle();
  check("remove", !!btn("Remove this robovac"), buttons(sheet()).map(b => b.textContent));
  await press(btn("Remove this robovac"));
  check("remove", asks.length === 1 && asks[0][0].startsWith("Remove Roborock S5 Max from PadSpan?") && asks[0][1] === "Remove", asks);
  check("remove", !h.sent.some(m => m.type === "padspan_ha/robot_fleet_remove"), "No: nothing sent");
  answer = true;
  await press(btn("Remove this robovac"));
  const rm = h.sent.find(m => m.type === "padspan_ha/robot_fleet_remove");
  check("remove", rm && rm.robot === "2" && Object.keys(rm).join() === "type,robot", rm);
  check("remove", !("robot" in statusCalls(h).slice(-1)[0]) && store[FL.LAST_KEY] === "1", statusCalls(h).slice(-1));
  RC.closeRobovacCard();
});

// A wall: the tabs (its controls are the robot's), never Robots.
await tryCase("wall", async () => {
  const h = fakeHass({ ...BASE, fleet: FLEET });
  RC.openRobovacCard({ hass: h, kiosk: true, toast: () => {} }, { lines: [], robot: "2" });
  await settle();
  check("wall", !!tab(sheet(), "2") && !btn("Add another robovac") && !btn("Remove this robovac") && !sheet().textContent.includes("Robovacs"),
    buttons(sheet()).map(b => b.textContent));
  RC.closeRobovacCard();
});

// From the round button without the Atlas card's answer: the last used first, then the one cleaning.
await tryCase("pick", async () => {
  store[FL.LAST_KEY] = "2";
  const fleet = [{ id: "1", name: "MOVA P10", status: "docked" }, { id: "2", name: "Roborock S5 Max", status: "docked" },
    { id: "3", name: "Roomba", status: "cleaning" }];
  const h = fakeHass({ ...BASE, fleet });
  RC.openRobovacCard({ hass: h, toast: () => {} }, { lines: [], pick: true });
  await settle();
  const calls = statusCalls(h);
  check("pick", calls[0].robot === "2" && calls.slice(-1)[0].robot === "3" && tab(sheet(), "3").getAttribute("aria-selected") === "true",
    calls.map(m => m.robot || "1"));
  RC.closeRobovacCard();
  // A robot removed meanwhile: robot 1's card.
  store[FL.LAST_KEY] = "4";
  const h2 = fakeHass(BASE);
  const orig = h2.callWS;
  h2.callWS = async (msg) => { if (msg.robot === "4") { h2.sent.push(msg); const e = new Error("gone"); e.code = "unknown_robot"; throw e; } return orig(msg); };
  store[FL.LAST_KEY] = "4";
  RC.openRobovacCard({ hass: h2, toast: () => {} }, { lines: [], robot: "4" });
  await settle();
  check("pick", !("robot" in statusCalls(h2).slice(-1)[0]) && store[FL.LAST_KEY] === "1", statusCalls(h2));
  RC.closeRobovacCard();
  delete store[FL.LAST_KEY];
});

// The Atlas's corner card: one robot as before; two, the one cleaning read and shown, tabs, its presses naming it,
// and the round button opening it.
await tryCase("atlas", async () => {
  const docked = { shown: true, kind: "ha_vacuum", state: { status: "docked", battery: 90, charging: true },
    run: null, presets: [{ id: "full" }], can: { start: true, rooms: false, pause: false, home: false }, poll_s: 5, beacon: null };
  const robots = [{ id: "1", name: "MOVA P10", shown: true, status: "docked" }, { id: "2", name: "Roborock S5 Max", shown: true, status: "cleaning" }];
  const reads = [], acts = [], opened = [];
  const card = RA.createRobotCard({
    read: async (robot) => {
      reads.push(robot);
      return robot === "2" ? { ...docked, robot: "2", robots, state: { status: "cleaning", battery: 60 },
        can: { start: false, rooms: false, pause: true, home: true } } : { ...docked, robot: "1", robots };
    },
    // robot_vacuum_clean answers with that robot's fresh read, naming the robots as the read does (fleet_read).
    act: async (d) => { acts.push(d); return { ok: true, ...docked, robot: d.robot || "1", robots }; },
    openCard: (r) => opened.push(r), admin: () => true, toast: () => {}, redraw: () => {},
  });
  card.node({ on: true, look: "flat" });
  await settle();
  const el = card.node({ on: true, look: "flat" });
  check("atlas", reads.join() === "1,2", reads);
  check("atlas", tab(el, "2") && tab(el, "2").getAttribute("aria-selected") === "true" && el.textContent.includes("Cleaning"), el.textContent);
  await press(buttons(el).find(b => b.getAttribute("data-robot-atlas") === "pause"));
  check("atlas", acts.length === 1 && acts[0].robot === "2" && acts[0].action === "pause", acts);
  await press(buttons(el).find(b => b.getAttribute("data-robot-atlas") === "open-card"));
  check("atlas", opened.join() === "2", opened);
  await press(tab(card.node({ on: true, look: "flat" }), "1"));
  check("atlas", reads.slice(-1)[0] === "1" && store[FL.LAST_KEY] === "1", reads);
  card.stop();
  // One robot: read("1"), no tabs, the round button opens with no robot (the card picks: robot 1).
  const one = [], open1 = [];
  const c1 = RA.createRobotCard({ read: async (r) => { one.push(r); return docked; }, act: async () => ({ ok: true }),
    openCard: (r) => open1.push(r), admin: () => true, toast: () => {}, redraw: () => {} });
  c1.node({ on: true }); await settle();
  const e1 = c1.node({ on: true });
  check("atlas", one.join() === "1" && !all(e1).some(n => n.getAttribute && n.getAttribute("data-robot-tabs") !== null), one);
  await press(buttons(e1).find(b => b.getAttribute("data-robot-atlas") === "open-card"));
  check("atlas", open1.length === 1 && open1[0] === undefined, open1);
  c1.stop();
  delete store[FL.LAST_KEY];
});

// Each robot on the Atlas under its own name, with its own key and hold; one robot exactly as before.
await tryCase("tracked", async () => {
  const v = (x, extra) => ({ x_m: x, y_m: 1, floor_id: "main", map_id: "m", ts: Date.now() / 1000, ...extra });
  const one = TR.vacuumsOf({ vacuum: v(1) });
  check("tracked", one.length === 1 && one[0].key === "vacuum" && one[0].name === "Robovac" && !("robot" in one[0])
    && one[0].card.title === "Robovac", one);
  check("tracked", JSON.stringify(TR.vacuumOf({ vacuum: v(1) })) === JSON.stringify(one[0]), "vacuumOf as before");
  const two = TR.vacuumsOf({ vacuum: v(1), vacuums: [v(1, { robot: "1", name: "MOVA P10" }), v(4, { robot: "2", name: "Roborock S5 Max", progress: { pct: 40 } })] });
  check("tracked", two.map(w => w.key).join() === "vacuum,vacuum:2" && two.map(w => w.name).join() === "MOVA P10,Roborock S5 Max"
    && two[1].robot === "2" && !("robot" in two[0]) && two[1].badge === "40 %" && two[1].card.title === "Roborock S5 Max", two);
  check("tracked", TR.isVacuumKey("vacuum") && TR.isVacuumKey("vacuum:3") && !TR.isVacuumKey("beacon:vacuum") && !TR.isVacuumKey("vacuums"));
  // A robot without a spot is not drawn; an empty list draws none (snapshot.vacuums only with two robots or more).
  check("tracked", TR.vacuumsOf({ vacuums: [] }).length === 0 && TR.vacuumsOf({ vacuums: [{ robot: "2" }] }).length === 0);
});

// The words in German (group robot2).
await tryCase("german", async () => {
  await I.useLanguage({ language: "de" }, ["robot", "robot2", "aboard2"]);
  const h = fakeHass({ ...BASE, fleet: FLEET });
  RC.openRobovacCard({ hass: h, toast: () => {} }, { lines: [], robot: "2" });
  await settle();
  check("german", !!btn("Weiteren Saugroboter hinzufügen") && !!btn("Diesen Saugroboter entfernen"), buttons(sheet()).map(b => b.textContent));
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["robot", "robot2", "aboard2"]);
});

// ── after review (2026-12-01) ─────────────────────────────────────────────────────────────────────────────────────

const VI = await import(pathToFileURL(join(WWW, "views", "vacuum_import.js")).href);
const W = await import(pathToFileURL(join(WWW, "views", "robovac_works.js")).href);
function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const deferred = () => { let res; const p = new Promise(r => { res = r; }); return { p, res }; };

// The Mapping block (locked: Unlink acts on the link it shows) follows the robot last used; it never shows one robot's
// data while acting on another, and an answer for a robot no longer shown is dropped.
await tryCase("mapping", async () => {
  const sent = [], gates = {};
  const status = (who) => ({ link: { enabled: true, map_id: `m${who}` }, walker: { enabled: false, tag: "" }, pending: 0,
    run: null, runs: [], who, fleet: FLEET });
  const ctx = {
    hass: { states: {}, user: { is_admin: true } }, state: { _vacuumImport: { open: false } },
    helpers: { el, errorText: (e) => String(e && e.message) }, toast: () => {},
    actions: {
      renderRooms: () => {},
      wsCall: async (type, data) => {
        const who = (data && data.robot) || "1";
        sent.push({ type, ...(data || {}) });
        if (gates[who]) await gates[who].p;
        return type === "padspan_ha/vacuum_status" ? status(who) : { ok: true };
      },
    },
  };
  const confirm0 = globalThis.confirm;
  globalThis.confirm = () => true;
  const st = () => ctx.state._vacuumImport;
  delete store[FL.LAST_KEY];
  const row = VI.vacuumImportBlock(ctx, "main", { needs: "" });
  await press(all(row).find(n => n.localName === "button" && n.textContent.includes("Robovac")));   // opened: read
  check("mapping", st().status && st().status.who === "1" && sent.every(m => !("robot" in m)), sent);
  // A card's tab picked robot 2: the block forgets robot 1's data and reads robot 2's before anything can be pressed.
  ctx.state._robotPick = { s: { driver: { entity_id: "vacuum.mova_p10" } }, robot: "1" };
  store[FL.LAST_KEY] = "2";
  gates["2"] = deferred();
  let box = VI.vacuumImportBlock(ctx, "main", { needs: "" });
  check("mapping", st().robot === "2" && st().status === null && ctx.state._robotPick === null, { robot: st().robot, status: st().status, pick: !!ctx.state._robotPick });
  check("mapping", !all(box).some(n => n.localName === "button" && n.textContent === "Unlink robovac"), "nothing to press yet");
  // Robot 1 picked again while robot 2's read is out: robot 2's answer, landing late, is dropped.
  store[FL.LAST_KEY] = "1";
  VI.vacuumImportBlock(ctx, "main", { needs: "" });
  await settle();
  gates["2"].res(); await settle();
  check("mapping", st().robot === "1" && st().status && st().status.who === "1", st().status);
  // Robot 2 again: its data, and Unlink sent to robot 2.
  store[FL.LAST_KEY] = "2";
  delete gates["2"];
  VI.vacuumImportBlock(ctx, "main", { needs: "" });
  await settle();
  box = VI.vacuumImportBlock(ctx, "main", { needs: "" });
  check("mapping", st().status && st().status.who === "2", st().status);
  const unlink = all(box).find(n => n.localName === "button" && n.textContent === "Unlink robovac");
  await press(unlink);
  const un = sent.filter(m => m.type === "padspan_ha/vacuum_link_set").pop();
  check("mapping", un && un.unlink === true && un.robot === "2", un);
  // The robot picker is one robot's too (robovac_works.js pickPart).
  const pbox = el("div");
  W.pickPart({ ...ctx, _robot: "2" }, pbox);
  check("mapping", ctx.state._robotPick && ctx.state._robotPick.robot === "2", ctx.state._robotPick && ctx.state._robotPick.robot);
  globalThis.confirm = confirm0;
  delete store[FL.LAST_KEY];
});

const poll = () => { const t = timerQueue.filter(Boolean)[0]; timerQueue.length = 0; return t ? t.fn() : Promise.resolve(); };

// The Atlas card: the robot shown removed on another screen (unknown_robot): robot 1's card, not a hidden one.
await tryCase("atlas-removed", async () => {
  timerQueue.length = 0;
  const docked = { shown: true, kind: "ha_vacuum", state: { status: "docked", battery: 90 }, run: null,
    presets: [{ id: "full" }], can: { start: true, rooms: false, pause: false, home: false }, poll_s: 5, beacon: null };
  const robots = [{ id: "1", name: "MOVA P10", status: "docked" }, { id: "2", name: "Roborock S5 Max", status: "docked" }];
  store[FL.LAST_KEY] = "2";
  const reads = [];
  let gone = false;
  const card = RA.createRobotCard({
    read: async (robot) => {
      reads.push(robot);
      if (robot === "2" && gone) { const e = new Error("gone"); e.code = "unknown_robot"; throw e; }
      return gone ? { ...docked } : { ...docked, robot, robots };
    },
    act: async () => ({ ok: true }), openCard: () => {}, admin: () => true, toast: () => {}, redraw: () => {},
  });
  card.node({ on: true }); await settle();
  check("atlas-removed", reads.join() === "1,2", reads);
  gone = true;
  await poll(); await settle();                       // its next read: robot 2 is no longer there
  const el1 = card.node({ on: true });
  check("atlas-removed", reads.slice(-2).join() === "2,1" && !!el1 && el1.textContent.includes("Docked"),
    [reads, el1 && el1.textContent]);
  card.stop();
  timerQueue.length = 0;
  delete store[FL.LAST_KEY];
});

// The Atlas card: a tab picked while a read is out reads the new robot; the old answer is never drawn under its tab.
await tryCase("atlas-midread", async () => {
  timerQueue.length = 0;
  const base = { shown: true, kind: "ha_vacuum", run: null, presets: [{ id: "full" }], poll_s: 5, beacon: null };
  const robots = [{ id: "1", name: "MOVA P10", status: "docked" }, { id: "2", name: "Roborock S5 Max", status: "docked" }];
  delete store[FL.LAST_KEY];
  const reads = [], acts = [];
  let hold = null;
  const card = RA.createRobotCard({
    read: async (robot) => {
      reads.push(robot);
      if (hold && robot === "1") await hold.p;
      return robot === "2" ? { ...base, robot: "2", robots, state: { status: "cleaning", battery: 50 }, can: { pause: true, home: true } }
        : { ...base, robot: "1", robots, state: { status: "docked", battery: 90 }, can: { start: true } };
    },
    act: async (d) => { acts.push(d); return { ok: true }; }, openCard: () => {}, admin: () => true, toast: () => {}, redraw: () => {},
  });
  card.node({ on: true }); await settle();
  hold = deferred();
  const slow = poll();                                 // robot 1's poll goes out, and is slow...
  await tick();
  await press(tab(card.node({ on: true }), "2"));      // ...robot 2 picked meanwhile
  let el2 = card.node({ on: true });
  check("atlas-midread", !buttons(el2).some(b => b.getAttribute("data-robot-atlas") === "preset-full"),
    ["robot 1's buttons under robot 2's tab", el2.textContent]);
  hold.res(); await slow; await settle(); await settle();
  el2 = card.node({ on: true });
  check("atlas-midread", reads[reads.length - 1] === "2" && el2.textContent.includes("Cleaning")
    && tab(el2, "2").getAttribute("aria-selected") === "true", [reads, el2.textContent]);
  await press(buttons(el2).find(b => b.getAttribute("data-robot-atlas") === "pause"));
  check("atlas-midread", acts.length === 1 && acts[0].robot === "2", acts);
  card.stop();
  timerQueue.length = 0;
});

// ── review round 2 (2026-12-01) ───────────────────────────────────────────────────────────────────────────────────

// A tab tapped: drawn at once (the new tab picked, the last robot's buttons gone), and a button left from before never
// acts on the robot just picked, even pressed before that robot's answer lands.
await tryCase("atlas-tap", async () => {
  timerQueue.length = 0;
  const base = { shown: true, kind: "ha_vacuum", run: null, presets: [{ id: "full" }], poll_s: 5, beacon: null };
  const robots = [{ id: "1", name: "MOVA P10", status: "cleaning" }, { id: "2", name: "Roborock S5 Max", status: "docked" }];
  delete store[FL.LAST_KEY];
  const reads = [], acts = [];
  let hold = null;
  const card = RA.createRobotCard({
    read: async (robot) => {
      reads.push(robot);
      if (hold && robot === "2") await hold.p;
      return robot === "2" ? { ...base, robot: "2", robots, state: { status: "docked", battery: 90 }, can: { start: true } }
        : { ...base, robot: "1", robots, state: { status: "cleaning", battery: 50 }, can: { pause: true, home: true } };
    },
    act: async (d) => { acts.push(d); return { ok: true }; }, openCard: () => {}, admin: () => true, toast: () => {}, redraw: () => {},
  });
  card.node({ on: true }); await settle();
  let el = card.node({ on: true });
  const oldPause = buttons(el).find(b => b.getAttribute("data-robot-atlas") === "pause");
  check("atlas-tap", !!oldPause && tab(el, "1").getAttribute("aria-selected") === "true", el.textContent);
  hold = deferred();
  await press(tab(el, "2"));                                   // robot 2's read is on its way
  el = card.node({ on: true });
  check("atlas-tap", tab(el, "2").getAttribute("aria-selected") === "true" && tab(el, "1").getAttribute("aria-selected") === "false"
    && !buttons(el).some(b => ["pause", "home", "preset-full"].includes(b.getAttribute("data-robot-atlas"))), el.textContent);
  await press(oldPause);                                       // robot 1's Pause, still under a finger
  check("atlas-tap", acts.length === 0, acts);
  hold.res(); await settle(); await settle();
  el = card.node({ on: true });
  check("atlas-tap", el.textContent.includes("Docked") && !!buttons(el).find(b => b.getAttribute("data-robot-atlas") === "preset-full"), el.textContent);
  card.stop();
  timerQueue.length = 0;
  delete store[FL.LAST_KEY];
});

// The full card of robot 2 hands the Mapping block its map camera (its import step): kept as the block turns to robot 2.
await tryCase("camera-handoff", async () => {
  const sent = [];
  const statusOf = (who) => ({ link: null, walker: { enabled: false, tag: "" }, pending: 0, run: null, runs: [], who });
  const base = {
    hass: { states: {}, user: { is_admin: true }, callWS: async (msg) => { sent.push(msg); return FIX_MQTT; } },
    state: { _vacuumImport: { open: true, robot: "1", status: statusOf("1") }, kioskMode: false },
    helpers: { el, errorText: (e) => String(e && e.message) }, toast: () => {},
    actions: {
      renderRooms: () => {},
      wsCall: async (type, data) => { sent.push({ type, ...(data || {}) }); return type.endsWith("vacuum_status") ? statusOf((data && data.robot) || "1") : FIX_MQTT; },
    },
  };
  // The Mapping block on robot 2 (its card's tab was picked): its picker opens robot 2's card.
  store[FL.LAST_KEY] = "2";
  const ctx2 = { ...base, _robot: "2", _base: base, actions: { ...base.actions, wsCall: (type, data) => base.actions.wsCall(type, FL.withRobot("2", data)) } };
  const pbox = el("div");
  W.pickPart(ctx2, pbox);
  await press(all(pbox).find(n => n.localName === "button" && n.textContent === "Open its card")); await settle();
  const cardEl = all(document.body).find(d => d.localName === "div" && d.className === "ps-robovac-card");
  const a = cardEl && all(cardEl).find(x => x.localName === "a" && x.textContent.startsWith("Import its map from"));
  check("camera-handoff", !!a && sent.some(m => m.type === "padspan_ha/vacuum_robot_status" && m.robot === "2"), sent.map(m => m.type + ":" + (m.robot || "1")));
  for (const f of (a._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: a });
  const st = base.state._vacuumImport;
  check("camera-handoff", st.cam === "camera.valetudo_robot_map_data" && st.camRobot === "2", { cam: st.cam, camRobot: st.camRobot });
  // The block drawn: it turns to robot 2 (its data afresh) and keeps the camera the card handed it.
  VI.vacuumImportBlock(base, "main");
  await settle();
  check("camera-handoff", st.robot === "2" && st.cam === "camera.valetudo_robot_map_data", { robot: st.robot, cam: st.cam });
  RC.closeRobovacCard();
  delete store[FL.LAST_KEY];
});

// ── review round 3 (2026-12-01) ───────────────────────────────────────────────────────────────────────────────────

// Full house pressed on robot 2; robot 1 picked while its confirm is open; Yes: the start goes to robot 2, never robot 1.
await tryCase("atlas-confirm", async () => {
  timerQueue.length = 0;
  const base = { shown: true, kind: "ha_vacuum", run: null, presets: [{ id: "full" }], poll_s: 5, beacon: null,
    state: { status: "docked", battery: 90, charging: true }, can: { start: true } };
  const robots = [{ id: "1", name: "MOVA P10", status: "docked" }, { id: "2", name: "Roborock S5 Max", status: "docked" }];
  store[FL.LAST_KEY] = "2";
  const acts = [];
  let answerYes = null;
  const ask = () => new Promise(r => { answerYes = r; });
  const card = RA.createRobotCard({
    read: async (robot) => ({ ...base, robot, robots }),
    act: async (d) => { acts.push(d); return { ok: true, ...base, robot: d.robot || "1", robots }; },
    openCard: () => {}, admin: () => true, toast: () => {}, redraw: () => {},
  });
  card.node({ on: true, ask }); await settle();
  let el = card.node({ on: true, ask });
  check("atlas-confirm", tab(el, "2").getAttribute("aria-selected") === "true", el.textContent);
  await press(buttons(el).find(b => b.getAttribute("data-robot-atlas") === "preset-full"));   // its confirm opens
  await press(tab(card.node({ on: true, ask }), "1"));                                       // robot 1 picked meanwhile
  await settle();
  check("atlas-confirm", tab(card.node({ on: true, ask }), "1").getAttribute("aria-selected") === "true", "robot 1 shown");
  answerYes(true); await settle(); await settle();
  check("atlas-confirm", acts.length === 1 && acts[0].robot === "2" && acts[0].preset_id === "full" && acts[0].confirm === true, acts);
  el = card.node({ on: true, ask });
  check("atlas-confirm", tab(el, "1").getAttribute("aria-selected") === "true", "the card stays on robot 1");
  card.stop();
  timerQueue.length = 0;
  delete store[FL.LAST_KEY];
});

// Two robots, each with its own rooms (2026-12-03) and its own pick (2026-12-04): a room picked and Go act on the robot
// they were drawn for only; another robot's tab clears the pick.
await tryCase("atlas-rooms", async () => {
  timerQueue.length = 0;
  const room = (id, name) => ({ id, name, rooms: 1, room: true });
  const base = { shown: true, kind: "ha_vacuum", run: null, poll_s: 5, beacon: null,
    state: { status: "docked", battery: 90, charging: true }, can: { start: true, rooms: true, pause: false, home: false } };
  const mine = { "1": [{ id: "full" }, room("room:Den", "Den"), room("room:Hall", "Hall")],
    "2": [{ id: "full" }, room("room:Kitchen", "Kitchen"), room("room:Pantry", "Pantry")] };
  const robots = [{ id: "1", name: "MOVA P10", status: "docked" }, { id: "2", name: "Roborock S5 Max", status: "docked" }];
  store[FL.LAST_KEY] = "2";
  const acts = [];
  const card = RA.createRobotCard({
    read: async (robot) => ({ ...base, robot, robots, presets: mine[robot] }),
    act: async (d) => { acts.push(d); return { ok: true, ...base, robot: d.robot || "1", robots, presets: mine[d.robot || "1"] }; },
    openCard: () => {}, admin: () => true, toast: () => {}, redraw: () => {},
  });
  const view = () => card.node({ on: true });
  card.node({ on: true }); await settle();
  const names = (n) => buttons(n).filter(b => /^preset-room:/.test(b.getAttribute("data-robot-atlas") || "")).map(b => b.textContent);
  const goOf = (n) => buttons(n).find(b => b.getAttribute("data-robot-atlas") === "go");
  check("atlas-rooms", JSON.stringify(names(view())) === JSON.stringify(["Kitchen", "Pantry"]), names(view()));
  // Robot 2: Pantry then Kitchen picked; its Go drawn.
  await press(buttons(view()).find(b => b.textContent === "Pantry"));
  await press(buttons(view()).find(b => b.textContent === "Kitchen"));
  const staleGo = goOf(view());
  check("atlas-rooms", staleGo && staleGo.textContent === "Go · 2 rooms", names(view()));
  // Robot 1's tab: robot 1's rooms, none picked, no Go; robot 2's Go left on screen acts on nobody.
  await press(tab(view(), "1")); await settle();
  check("atlas-rooms", JSON.stringify(names(view())) === JSON.stringify(["Den", "Hall"]) && !goOf(view()), names(view()));
  await press(staleGo);
  check("atlas-rooms", acts.length === 0, acts);
  // Robot 1's own pick and Go go to robot 1 (robot 1's request names none).
  await press(buttons(view()).find(b => b.textContent === "Hall"));
  await press(goOf(view()));
  check("atlas-rooms", acts.length === 1 && !("robot" in acts[0]) && acts[0].preset_id === "rooms"
    && JSON.stringify(acts[0].room_ids) === JSON.stringify(["room:Hall"]) && acts[0].confirm === true, acts);
  // Back on robot 2: its pick was cleared when the tab changed; picked afresh, Go names robot 2.
  await press(tab(view(), "2")); await settle();
  check("atlas-rooms", !goOf(view()) && !names(view()).some(n => n.startsWith("✓")), names(view()));
  await press(buttons(view()).find(b => b.textContent === "Kitchen"));
  await press(buttons(view()).find(b => b.textContent === "Pantry"));
  await press(goOf(view()));
  check("atlas-rooms", acts.length === 2 && acts[1].robot === "2" && JSON.stringify(acts[1].room_ids) === JSON.stringify(["room:Kitchen", "room:Pantry"]), acts);
  card.stop();
  timerQueue.length = 0;
  delete store[FL.LAST_KEY];
});

// A camera picked in the Mapping block for robot 2 is robot 2's: back on robot 1, it is not the camera there.
await tryCase("camera-robot", async () => {
  const statusOf = (who) => ({ link: null, walker: { enabled: false, tag: "" }, pending: 0, run: null, runs: [], who });
  const ctx = {
    hass: { states: { "camera.p10_map": {}, "camera.s5_map": {} }, user: { is_admin: true } },
    state: { _vacuumImport: { open: true, robot: "1", status: statusOf("1"), cam: "camera.p10_map", camRobot: "1" },
             model: { floors: [{ id: "main", name: "Main" }] }, kioskMode: false },
    helpers: { el, errorText: (e) => String(e && e.message) }, toast: () => {},
    actions: {
      renderRooms: () => {}, mapsRefresh: async () => {}, modelRefresh: async () => {},
      wsCall: async (type, data) => (type.endsWith("vacuum_status") ? statusOf((data && data.robot) || "1") : { ok: true }),
    },
  };
  const st = ctx.state._vacuumImport;
  store[FL.LAST_KEY] = "2";                                   // robot 2's card used: the block turns to robot 2
  VI.vacuumImportBlock(ctx, "main"); await settle();
  const box = VI.vacuumImportBlock(ctx, "main");
  check("camera-robot", st.robot === "2" && !st.cam, { robot: st.robot, cam: st.cam });
  const sel = all(box).find(n => n.localName === "select" && all(n).some(o => o.textContent === "camera.s5_map"));
  check("camera-robot", !!sel, "the camera list");
  sel.value = "camera.s5_map";
  for (const f of (sel._listeners.change || []).slice()) f({ currentTarget: sel, target: sel });
  check("camera-robot", st.cam === "camera.s5_map" && st.camRobot === "2", { cam: st.cam, camRobot: st.camRobot });
  store[FL.LAST_KEY] = "1";                                   // back on robot 1
  VI.vacuumImportBlock(ctx, "main"); await settle();
  check("camera-robot", st.robot === "1" && st.cam !== "camera.s5_map", { robot: st.robot, cam: st.cam });
  delete store[FL.LAST_KEY];
});

process.stdout.write(JSON.stringify({ cases, failures }) + "\n", () => process.exit(0));
