// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Beacon improvement program on the Atlas's robot card (views/robovac_atlas.js hooks A-D, contracts §21.9.4 and
// §21.11.4 point 3), RUN through createRobotCard against the hand-off answers (tests/fixtures/robot/beacon/
// atlas_beacon_*.json, the same files tests/test_robot_beacon_joined.py builds from the real handler): a reading's
// "Beacon reading", its time left and Skip first, sent with no confirm; a reading the robot did not resume from, with
// Resume; docked, Bypass after the presets (and after Dock where it is offered), Full house and the preset still there.
//
// usage: robovac_atlas_beacon.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install, timerQueue } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_atlas_beacon.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, String(e && e.stack || e)); } };

globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const RA = await import(pathToFileURL(join(WWW, "views", "robovac_atlas.js")).href);
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/beacon/${name}.json`, import.meta.url), "utf-8"));
const READING = FIX("atlas_beacon_reading"), STUCK = FIX("atlas_beacon_stuck"), DOCKED = FIX("atlas_beacon_docked");
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 4; i++) await tick(); };
const all = (n, out = []) => { for (const c of n.children || []) { out.push(c); all(c, out); } return out; };
const buttons = (el) => all(el).filter(n => n.localName === "button");
const words = (el) => buttons(el).map(b => b.textContent);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await settle(); };

function make(answer) {
  const log = { acts: [], asks: [], toasts: [] };
  const card = RA.createRobotCard({
    read: async () => JSON.parse(JSON.stringify(answer)),
    act: async (d) => { log.acts.push(d); return { ok: true, ...JSON.parse(JSON.stringify(answer)) }; },
    count: () => {}, toast: (m, bad) => log.toasts.push([m, !!bad]), redraw: () => {},
  });
  const opts = { on: true, wall: false, look: "flat", foot: 0, ask: async (q) => { log.asks.push(q); return true; } };
  return { card, log, opts };
}
const open = async (answer) => { timerQueue.length = 0; const m = make(answer); m.card.node(m.opts); await settle(); return { ...m, el: m.card.node(m.opts) }; };

await tryCase("reading", async () => {
  const { card, log, el } = await open(READING);
  const text = el.textContent;
  check("reading", text.includes("Beacon reading · battery 71 %") && !text.includes("Paused") && text.includes("45 s left · Kitchen"), text);
  check("reading", JSON.stringify(words(el)) === JSON.stringify(["Skip", "Dock"]), words(el));
  await press(buttons(el)[0]);
  check("reading", JSON.stringify(log.acts) === JSON.stringify([{ action: "beacon_skip" }]) && log.asks.length === 0
    && log.toasts.some(t => t[0] === "Skipped: the robovac carries on cleaning" && !t[1]), log);
  card.stop();
});

await tryCase("stuck", async () => {
  const { card, log, el } = await open(STUCK);
  const text = el.textContent;
  check("stuck", text.includes("Paused · battery 70 %") && text.includes("The beacon reading ended but the robovac did not resume: tap Resume.")
    && JSON.stringify(words(el)) === JSON.stringify(["Resume", "Dock"]), [text, words(el)]);
  await press(buttons(el)[0]);
  check("stuck", JSON.stringify(log.acts) === JSON.stringify([{ action: "beacon_skip" }]) && log.asks.length === 0, log);
  card.stop();
});

await tryCase("docked-bypass", async () => {
  const { card, log, el } = await open(DOCKED);
  check("docked-bypass", JSON.stringify(words(el)) === JSON.stringify(["Full house", "Kitchen + hall", "Bypass beacon improvement program"]), words(el));
  await press(buttons(el)[2]);
  check("docked-bypass", JSON.stringify(log.acts) === JSON.stringify([{ action: "beacon_bypass" }]) && log.asks.length === 0
    && log.toasts.some(t => t[0] === "Bypassed: the next clean makes no beacon readings"), log);
  card.stop();
  // Dock offered too (the robot cleaning, no reading): Bypass comes after it.
  const cleaning = { ...DOCKED, state: { status: "cleaning", battery: 80, charging: null },
    can: { start: false, rooms: false, pause: true, home: true }, beacon: { ...DOCKED.beacon, outing: true } };
  const c = await open(cleaning);
  check("docked-bypass", JSON.stringify(words(c.el)) === JSON.stringify(["Pause", "Dock", "Bypass beacon improvement program"]), words(c.el));
  c.card.stop();
  // Bypassed: its line, and Turn back on.
  const by = await open({ ...DOCKED, beacon: { ...DOCKED.beacon, bypass: { on: true, next: true } } });
  check("docked-bypass", by.el.textContent.includes("Beacon readings bypassed for the next clean")
    && words(by.el).at(-1) === "Turn back on", [by.el.textContent, words(by.el)]);
  by.card.stop();
  // The program off (beacon null): the card as before.
  const off = await open({ ...DOCKED, beacon: null });
  check("docked-bypass", JSON.stringify(words(off.el)) === JSON.stringify(["Full house", "Kitchen + hall"]) && !off.el.textContent.includes("eacon"), words(off.el));
  off.card.stop();
});

process.stdout.write(JSON.stringify({ cases, failures }) + "\n", () => process.exit(0));
