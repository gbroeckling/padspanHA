// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The robovac card (views/robovac_card.js), RUN against a fake Home Assistant
// connection: what a room location run needs and what is missing, Start /
// Pause / Dock and the run's Start, Stop and Undo each sending their command,
// the 401 said plainly, nothing reached for someone who is not an
// administrator, the switch for Wi-Fi while it cleans, a run ended by the tag
// coming off the robot, a map the robot made again, spots averaged with another
// run's visit, and its words in German. And a robot PadSpan reaches through
// Home Assistant (2026-11-27), from the contract's fixture statuses
// (tests/fixtures/robot/status_*.json): how PadSpan reaches it, what works
// with it, its own buttons and words, and the one-time OK for a kind PadSpan
// has never driven. And a robot's map moved since it was linked: the way to
// re-fit it.
//
// usage: robovac_card.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_card.mjs <www/padspan-ha dir>"); process.exit(2); }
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

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const RC = await import(pathToFileURL(join(WWW, "views", "robovac_card.js")).href);
// The contract's statuses (robot_contracts.md §5), the same files the backend's own test builds from its handlers.
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const sheet = () => all(document.body, "div").find(d => d.className === "ps-robovac-card");
const btn = (label) => all(sheet(), "button").find(b => b.textContent === label);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await tick(); };

const FINDINGS = {
  points: 24, runs: 2,
  findings: [
    { source: "aa:bb:cc:00:00:01", name: "Hall plug", kind: "moved", spots: 16, rms_before: 7.2, rms_after: 2.1,
      placed: { x_m: 2.5, y_m: 5, floor_id: "main", room: "Kitchen" }, found: { x_m: 6.5, y_m: 5, floor_id: "main", room: "Hall", distance_m: 4.0 } },
    { source: "upstairs-proxy", name: "Upstairs proxy", kind: "other_floor", spots: 16, strong: 9, strongest_dbm: -48.5, rms_before: null, rms_after: 1.9,
      placed: { x_m: 3, y_m: 3, floor_id: "upper", room: "" }, found: { x_m: 3, y_m: 3, floor_id: "main", room: "Kitchen", distance_m: null } },
  ],
  fine: [{ source: "k", name: "Kitchen plug", spots: 16, rms: 1.8 }],
  thin: [{ source: "g", name: "Garage", spots: 3, why: "few" }, { source: "o", name: "Office", spots: 8, why: "around" }],
};
const READY = {
  robot: { url: "http://192.168.1.50", auth: false, level: "heavy", level_picked: false, applied: null },
  link: { map: true, valetudo: true, on: true, vacuum_entity: "" },
  tag: { address: "AA:BB:CC:DD:EE:FF", receivers: 3, age_s: 1 },
  state: { status: "docked", battery: 87, charging: true },
  run: null, runs: [], rooms: ["Kitchen", "Hall"],
};
let ATLAS_ANSWER = null;
function fakeHass(status, admin = true, refuse = null) {
  const sent = [];
  return {
    sent,
    user: { is_admin: admin },
    callWS: async (msg) => {
      sent.push(msg);
      if (refuse) { const e = refuse(msg); if (e) throw e; }
      if (msg.type === "padspan_ha/vacuum_robot_status") return typeof status === "function" ? status() : status;
      if (msg.type === "padspan_ha/vacuum_run_start") return { ok: true, run: { spots: 9 } };
      if (msg.type === "padspan_ha/vacuum_run_undo") return { ok: true, removed: 4 };
      if (msg.type === "padspan_ha/vacuum_findings") return FINDINGS;
      // The Atlas card's answer, where a case sets one (the presets to start on the full card).
      if (msg.type === "padspan_ha/robot_vacuum_atlas" && ATLAS_ANSWER) return ATLAS_ANSWER;
      return { ok: true };
    },
  };
}
async function open(status, admin = true, lines = ["Where its own map says it is"], kiosk = false, refuse = null, extra = {}) {
  const hass = fakeHass(status, admin, refuse), toasts = [];
  RC.openRobovacCard({ hass, kiosk, toast: (m, bad) => toasts.push([m, !!bad]), ...extra }, { lines });
  await tick(); await tick();
  return { hass, toasts };
}
const types = (h) => h.sent.map(m => m.type.replace("padspan_ha/", ""));

// Nothing set up: each thing a run needs says it is missing, and Start a run waits.
{
  const { hass } = await open({ ...READY, robot: { url: "", auth: false }, link: { map: false, valetudo: false }, tag: { address: "", receivers: 0, age_s: null }, state: null, rooms: undefined });
  const text = sheet().textContent;
  check("setup", types(hass)[0] === "vacuum_robot_status" && hass.sent[0].rooms === true, hass.sent);
  check("setup", text.includes("✗ The robovac's address") && text.includes("✗ Its map: import it from Valetudo") && text.includes("✗ The tag on the robovac"), text);
  check("setup", text.includes("Not an AirTag or a Tile"), text);
  check("setup", btn("Start a run") && btn("Start a run").disabled === true, btn("Start a run") && btn("Start a run").disabled);
  check("setup", !btn("Dock"), "no robot read, no Dock");
  RC.closeRobovacCard();
  check("setup", !sheet(), "closed");
}

// Ready: the robot's state, Start / Pause / Dock, a run started for one room.
{
  const { hass, toasts } = await open(READY);
  const text = sheet().textContent;
  check("ready", text.includes("Docked · battery 87 % (charging)") && text.includes("✓ The tag on the robovac is heard now by 3 receivers"), text);
  check("ready", !text.includes("Not an AirTag"), "the beacon note only when the tag is missing or not heard");
  await press(btn("Dock"));
  check("ready", hass.sent.some(m => m.type === "padspan_ha/vacuum_robot_control" && m.action === "home"), hass.sent);
  await press(btn("Pause"));
  await press(btn("Start"));
  check("ready", hass.sent.filter(m => m.type === "padspan_ha/vacuum_robot_control").map(m => m.action).join() === "home,pause,start", hass.sent);
  const sel = all(sheet(), "select")[0];
  check("ready", sel && sel.children.map(o => o.textContent).join("|") === "All rooms|Kitchen|Hall", sel && sel.children.map(o => o.textContent));
  sel.value = "Hall"; for (const f of sel._listeners.change || []) f({});
  check("ready", btn("Start a run").disabled === false, "ready to start");
  await press(btn("Start a run"));
  const start = hass.sent.find(m => m.type === "padspan_ha/vacuum_run_start");
  check("ready", start && start.room === "Hall" && toasts.some(([m]) => m === "Run started: 9 spots"), { start, toasts });
  RC.closeRobovacCard();
}

// A run going: its progress and Stop; the robot's own buttons wait.
{
  const { hass } = await open({ ...READY, run: { id: "rr_1", at_room: "Kitchen", spot: 3, spots: 9, added: 2, skipped: 0, state: "running" } });
  const text = sheet().textContent;
  check("running", text.includes("Running in Kitchen: spot 3 of 9, 2 added, 0 skipped"), text);
  check("running", btn("Dock").disabled && btn("Start").disabled && !btn("Start a run"), "buttons while running");
  await press(btn("Stop"));
  check("running", types(hass).includes("vacuum_run_stop"), hass.sent);
  RC.closeRobovacCard();
}

// The last run, and Undo this run (asked first), exactly its id.
{
  const last = { id: "rr_7", started: "2026-11-24T18:02:11+00:00", state: "finished", added: 4, skipped: 1, points_kept: 4, undone: false, small: ["Closet"] };
  const { hass, toasts } = await open({ ...READY, runs: [last] });
  const text = sheet().textContent;
  check("undo", text.includes("Last run, 2026-11-24 18:02 UTC: 4 points added, 1 spots skipped, finished.") && text.includes("Too small for a spot: Closet"), text);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return true; };
  await press(btn("Undo this run"));
  const undo = hass.sent.find(m => m.type === "padspan_ha/vacuum_run_undo");
  check("undo", undo && undo.run_id === "rr_7" && /Remove the 4 points this run added/.test(asked || "") && toasts.some(([m]) => m === "Removed 4 points"), { undo, asked, toasts });
  RC.closeRobovacCard();
  // Undone already: said, no button; an older run with points still has its own Undo.
  const older = { id: "rr_3", started: "2026-11-20T09:00:00+00:00", state: "finished", added: 6, skipped: 0, points_kept: 6, undone: false, room: "Hall" };
  const { hass: h2 } = await open({ ...READY, runs: [{ ...last, undone: true }, older] });
  check("undo", !btn("Undo this run") && sheet().textContent.includes("Undone: its points were taken out of calibration.")
    && sheet().textContent.includes("2026-11-20 09:00 UTC, Hall: 6 points"), sheet().textContent);
  await press(btn("Undo"));
  check("undo", h2.sent.some(m => m.type === "padspan_ha/vacuum_run_undo" && m.run_id === "rr_3"), h2.sent);
  RC.closeRobovacCard();
}

// The robot answers 401: said plainly, with the login boxes.
{
  await open({ ...READY, state: { error: "auth", text: "HTTP 401" } });
  const text = sheet().textContent;
  check("auth", text.includes("(HTTP 401)") && text.includes("Valetudo user name and password"), text);
  check("auth", all(sheet(), "input").some(i => i.type === "password") && btn("Start a run").disabled, "login boxes, no run");
  RC.closeRobovacCard();
}

// The robot calibration slider (2026-12-11): Off, Light, Medium, Heavy, none picked for the owner; Start waits for one.
{
  const { hass } = await open({ ...READY, robot: { ...READY.robot, level: null } });
  let text = sheet().textContent;
  const slider = all(sheet(), "input").find(i => i.getAttribute && i.getAttribute("data-robovac") === "level");
  check("choice", text.includes("Calibration from the robovac") && ["Off", "Light", "Medium", "Heavy"].every(w => btn(w))
    && text.includes("Choose one before the first run.") && !!slider, text);
  check("choice", btn("Start a run").disabled === true, "Start waits for a pick");
  await press(btn("Medium"));
  check("choice", hass.sent.some(m => m.type === "padspan_ha/vacuum_robot_level_set" && m.level === "medium"), hass.sent);
  RC.closeRobovacCard();
  // A level picked: its own sentence, and the promise that no point already there is changed.
  await open({ ...READY, robot: { ...READY.robot, level: "light" } });
  text = sheet().textContent;
  check("choice", text.includes("A new point at a quarter of your points' weight") && text.includes("A new point never changes one already there")
    && !text.includes("Choose one before the first run."), text);
  RC.closeRobovacCard();
  // Changed later: what it would do to earlier runs, applied or left; once applied, undoable.
  const { hass: h2 } = await open({ ...READY, robot: { ...READY.robot, level: "off" }, use_change: { add: 0, remove: 12, reweight: 0, old_runs: 1 } });
  text = sheet().textContent;
  check("choice", text.includes("Earlier runs, by this level: 0 points would be added, 12 taken out, 0 counted differently.")
    && text.includes("1 run from before this choice existed stays as it is."), text);
  check("choice", !text.includes("by hand") && !text.includes("earlier version"), "nothing deleted by hand, no old runs: not said");
  globalThis.confirm = () => true;
  await press(btn("Apply to earlier runs"));
  await press(btn("Leave them as they are"));
  check("choice", h2.sent.filter(m => m.type === "padspan_ha/vacuum_robot_use_apply").map(m => !!m.leave).join() === "false,true", h2.sent);
  RC.closeRobovacCard();
  // Spots deleted by hand and runs from an earlier version (third review, 2026-11-27): said, kept as they are.
  await open({ ...READY, robot: { ...READY.robot, level: "heavy" }, use_change: { add: 3, remove: 0, reweight: 0, old_runs: 0, by_hand: 2, legacy: 1 } });
  const kept = sheet().textContent;
  check("choice", kept.includes("2 spots whose points you deleted by hand stay out.")
    && kept.includes("1 run from an earlier version stays as it is: its spots were never checked for a tag come off the robovac, so none of them is added now."), kept);
  RC.closeRobovacCard();
  const { hass: h3 } = await open({ ...READY, robot: { ...READY.robot, applied: { from: "heavy", to: "off", added: 0, removed: 12 } } });
  await press(btn("Undo this change"));
  check("choice", h3.sent.some(m => m.type === "padspan_ha/vacuum_robot_use_apply" && m.undo === true), h3.sent);
  RC.closeRobovacCard();
  // Each run's measured effect on the owner's own test spots, beside its Undo.
  await open({ ...READY, runs: [{ id: "rr_9", started: "2026-11-24T18:02:11+00:00", state: "finished", added: 5, skipped: 0, points_kept: 5, undone: false,
    accuracy: { before: { knn: { rooms_right_pc: 80, median_error_m: 1.4 } }, after: { knn: { rooms_right_pc: 86, median_error_m: 1.1 } } } }] });
  check("choice", sheet().textContent.includes("On your own test spots: rooms right 80 % before this run, 86 % after; typical error 1.4 m, then 1.1 m."), sheet().textContent);
  RC.closeRobovacCard();
}

// A wall (?kiosk=1): the robot's full controls (the owner, 2026-11-30: "More like the emergency lights button and card"),
// at the wall's own scale where the Atlas puts it (dialog_keys.js showCard; no fixed 1.35 of its own any more); nothing
// of Setup and results, which lead away or change calibration.
{
  await open({ ...READY, link: { ...READY.link, vacuum_entity: "vacuum.robot" }, runs: [{ id: "rr_7", state: "finished", added: 2, points_kept: 2, undone: false }] }, true, [], true);
  const text = sheet().textContent;
  check("wall", text.includes("Docked · battery 87 %") && btn("Start") && btn("Pause") && btn("Dock") && !sheet().style.zoom, [text, sheet().style.zoom]);
  check("wall", !btn("Start a run") && !btn("Find mistakes") && !btn("Undo this run") && !text.includes("Setup and results")
    && !btn("Open in Home Assistant") && !text.includes("Room location") && all(sheet(), "input").length === 0
    && !text.includes("The robovac's map"), text);
  RC.closeRobovacCard();
  // Its findings card, opened on a wall, has no link away.
  const FI = await import(pathToFileURL(join(WWW, "views", "robovac_findings.js")).href);
  FI.openFindings({ hass: fakeHass(READY), kiosk: true });
  await tick(); await tick();
  const card = all(document.body, "div").find(d => d.className === "ps-robovac-findings");
  check("wall", card && card.textContent.includes("Hall plug") && all(card, "a").length === 0, card && card.textContent);
  FI.closeFindings();
}

// Not an administrator: where it is, nothing read from the robot.
{
  const { hass } = await open(READY, false);
  const text = sheet().textContent;
  check("not-admin", hass.sent.length === 0 && text.includes("Where its own map says it is") && text.includes("Only an administrator"), { sent: hass.sent, text });
  check("not-admin", !btn("Dock") && !btn("Start a run"), "no buttons");
  RC.closeRobovacCard();
}

// Find mistakes: its own card, only findings, each with the link to that receiver's placement.
{
  const last = { id: "rr_7", started: "2026-11-24T18:02:11+00:00", state: "finished", added: 4, skipped: 0, points_kept: 4, undone: false };
  const { hass } = await open({ ...READY, runs: [last] });
  await press(btn("Find mistakes"));
  await tick(); await tick();
  const card = all(document.body, "div").find(d => d.className === "ps-robovac-findings");
  const text = card ? card.textContent : "";
  check("findings", hass.sent.some(m => m.type === "padspan_ha/vacuum_findings") && card, hass.sent);
  check("findings", text.includes("Hall plug") && text.includes("On the map it is in Kitchen.")
    && text.includes("Worth a look: its signal fits better 4 m from where the map has it. That is a guess from signal strength, not where it is.")
    && text.includes("From 16 spots: the readings are 7.2 dB off where the map has it, 2.1 dB off there.") && !text.includes("put it in Hall"), text);
  check("findings", text.includes("It may be on the wrong floor.") && text.includes("Not enough readings to judge: Garage (3)")
    && text.includes("Not enough readings around it to judge: Office"), text);
  const links = all(card, "a").map(a => a.href);
  check("findings", links[0] === "/padspan-ha?view=maps&tab=edit&receiver=aa%3Abb%3Acc%3A00%3A00%3A01" && links.length === 2, links);
  const FI = await import(pathToFileURL(join(WWW, "views", "robovac_findings.js")).href);
  FI.closeFindings();
  check("findings", !all(document.body, "div").some(d => d.className === "ps-robovac-findings"), "closed");
  RC.closeRobovacCard();
  // No run with points: no Find mistakes button.
  await open(READY);
  check("findings", !btn("Find mistakes"), "no points, no button");
  RC.closeRobovacCard();
}

// Wi-Fi while it cleans (2026-11-25): a switch, off by default, its one plain line; it sends vacuum_robot_set only.
{
  const { hass } = await open(READY);
  const text = sheet().textContent;
  const sw = btn("Collect Wi-Fi while it cleans");
  check("wifi-moving", sw && sw.getAttribute("role") === "switch" && sw.getAttribute("aria-checked") === "false" && text.includes("Off"), sw && sw.getAttribute("aria-checked"));
  check("wifi-moving", text.includes("These readings are taken on the move, count far less than its standing-still ones, and add one small request to the robovac every few seconds while it cleans."), text);
  await press(sw);
  const set = hass.sent.find(m => m.type === "padspan_ha/vacuum_robot_set");
  check("wifi-moving", set && set.wifi_moving === true && Object.keys(set).join() === "type,wifi_moving", set);
  RC.closeRobovacCard();
  const { hass: h2 } = await open({ ...READY, robot: { ...READY.robot, wifi_moving: true, wifi_moving_n: 12 } });
  const on = btn("Collect Wi-Fi while it cleans");
  check("wifi-moving", on.getAttribute("aria-checked") === "true" && sheet().textContent.includes("On") && sheet().textContent.includes("12 readings kept so far."), sheet().textContent);
  check("wifi-moving", !sheet().textContent.includes("live position is on"), "linked: no warning");
  await press(on);
  check("wifi-moving", h2.sent.some(m => m.type === "padspan_ha/vacuum_robot_set" && m.wifi_moving === false), h2.sent);
  RC.closeRobovacCard();
  await open({ ...READY, robot: { ...READY.robot, wifi_moving: true, wifi_moving_n: 0 }, link: { ...READY.link, on: false } });
  check("wifi-moving", sheet().textContent.includes("It reads only while the robovac's live position is on") && !sheet().textContent.includes("kept so far"), sheet().textContent);
  RC.closeRobovacCard();
  // Not on a wall, not for anyone but an administrator.
  await open(READY, true, [], true);
  check("wifi-moving", !btn("Collect Wi-Fi while it cleans") && !sheet().textContent.includes("on the move"), sheet().textContent);
  RC.closeRobovacCard();
  await open(READY, false);
  check("wifi-moving", !btn("Collect Wi-Fi while it cleans"), "not an administrator");
  RC.closeRobovacCard();
}

// The tag came off the robot (2026-11-27): the run's end says so plainly, with the spots left out.
{
  const last = { id: "rr_8", started: "2026-11-27T09:00:00+00:00", state: "beacon_off", added: 4, skipped: 0, points_kept: 4, undone: false, left_out: 3 };
  await open({ ...READY, runs: [last] });
  const text = sheet().textContent;
  check("beacon-off", text.includes("ended: the tag seems to have come off the robovac.")
    && text.includes("The tag seems to have come off the robovac: its readings stopped changing while the robovac moved.")
    && text.includes("The 3 spots it could not trust were left out and never reached calibration; the points it added before stay, and Undo this run takes them out too.")
    && text.includes("Put the tag back on top of the robovac before the next run."), text);
  check("beacon-off", btn("Undo this run"), "the points from before it can still be undone");
  RC.closeRobovacCard();
  await open({ ...READY, runs: [{ ...last, left_out: 1 }] });
  check("beacon-off", sheet().textContent.includes("The spot it could not trust was left out and never reached calibration;"), sheet().textContent);
  RC.closeRobovacCard();
  // The tag counts as on (2026-12-15): on any other end nothing is said to be unconfirmed or unchecked, not even of a run
  // an earlier version left out spots of.
  for (const old of [{ state: "finished", left_out: 2 }, { state: "stopped", left_out: 1 }, { state: "finished", left_out: 3, unchecked: 2 },
    { state: "finished", left_out: 0 }]) {
    await open({ ...READY, runs: [{ ...last, ...old }] });
    const fin = sheet().textContent;
    check("beacon-off", !fin.includes("come off the robovac") && !fin.includes("left out") && !fin.includes("could not be confirmed")
      && !fin.includes("could not be checked"), fin);
    RC.closeRobovacCard();
  }
}

// The robot's map made again since the import (a wiped map): the map line says why and what fixes it, and Start waits.
{
  const { hass } = await open({ ...READY, map_check: "map_changed" });
  const text = sheet().textContent;
  check("map-changed", text.includes("✗ The robovac's map has changed since it was imported, so its spots would land in the wrong places.")
    && text.includes("A robovac can lose its map and make a new one.") && text.includes("Importing its map again fixes it")
    && !text.includes("✓ Its map, imported from Valetudo"), text);
  check("map-changed", btn("Start a run") && btn("Start a run").disabled === true, "Start waits");
  check("map-changed", hass.sent[0].rooms === true, "read with the rooms");
  RC.closeRobovacCard();
  await open({ ...READY, map_check: "no_dock" });
  check("map-changed", sheet().textContent.includes("✗ The robovac's map shows no dock") && btn("Start a run").disabled, sheet().textContent);
  RC.closeRobovacCard();
  await open({ ...READY, map_check: null });
  check("map-changed", sheet().textContent.includes("✓ Its map, imported from Valetudo") && !btn("Start a run").disabled, sheet().textContent);
  RC.closeRobovacCard();
}

// Repeat visits averaged (2026-11-27): said under the last run; Undo says the other run's visit stays.
{
  const last = { id: "rr_9", started: "2026-11-27T09:00:00+00:00", state: "finished", added: 6, skipped: 0, points_kept: 6, undone: false, averaged: 4 };
  const { hass } = await open({ ...READY, runs: [last] });
  check("averaged", sheet().textContent.includes("4 spots averaged with other runs' visits to the same spots."), sheet().textContent);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return true; };
  await press(btn("Undo this run"));
  check("averaged", /Remove the 6 points this run added\? .* Where it was averaged with another run's visit, that visit stays\.$/.test(asked || "")
    && hass.sent.some(m => m.type === "padspan_ha/vacuum_run_undo" && m.run_id === "rr_9"), asked);
  RC.closeRobovacCard();
  const { hass: h2 } = await open({ ...READY, runs: [{ ...last, averaged: 0 }] });
  await press(btn("Undo this run"));
  check("averaged", !sheet().textContent.includes("averaged with") && /^Remove the 6 points/.test(asked || "") && !/that visit stays/.test(asked)
    && h2.sent.some(m => m.type === "padspan_ha/vacuum_run_undo"), asked);
  RC.closeRobovacCard();
}

// Stops an earlier version held for "Is the tag still on the robot?" (2026-11-27 to 2026-12-15): the tag counts as on now,
// nothing is asked, and the card offers to add them, one press each run (2026-12-16).
{
  const last = { id: "rr_5", started: "2026-11-27T09:00:00+00:00", state: "stopped", added: 3, skipped: 0, points_kept: 3, undone: false, held: 2 };
  const older = { id: "rr_4", started: "2026-11-26T08:00:00+00:00", state: "finished", added: 0, skipped: 0, points_kept: 0, undone: false, held: 1 };
  const { hass } = await open({ ...READY, runs: [last, older] });
  const text = sheet().textContent;
  check("held", text.includes("2 spots from the run of 2026-11-27 09:00 UTC were held back by an earlier version of PadSpan.")
    && text.includes("1 spot from the run of 2026-11-26 08:00 UTC was held back by an earlier version of PadSpan.")
    && text.includes("PadSpan counts the tag as on the robovac now. Nothing is added until you press")
    && !text.includes("Is the tag still on the robovac?") && !text.includes("your answer") && !btn("Yes") && !btn("No"), text);
  const row = all(sheet(), "div").find(d => d.getAttribute && d.getAttribute("data-robovac") === "held-rr_5");
  const add = row && all(row, "button").find(b => b.textContent === "Add them");
  check("held", row && all(row, "button").length === 1 && add, row && all(row, "button").map(b => b.textContent));
  await press(add);
  check("held", hass.sent.some(m => m.type === "padspan_ha/vacuum_run_confirm" && m.run_id === "rr_5" && m.on === true)
    && !hass.sent.some(m => m.type === "padspan_ha/vacuum_run_confirm" && m.on === false), hass.sent);
  RC.closeRobovacCard();
  await open({ ...READY, runs: [{ ...last, held: 0 }] });
  check("held", !sheet().textContent.includes("held back") && !btn("Add them"), "nothing held, nothing offered");
  RC.closeRobovacCard();
  await open({ ...READY, runs: [last] }, false);
  check("held", !sheet().textContent.includes("held back") && !btn("Add them"), "only an administrator adds them");
  RC.closeRobovacCard();
  await open({ ...READY, runs: [last] }, true, [], true);
  check("held", !sheet().textContent.includes("held back") && !btn("Add them"), "not on a wall");
  RC.closeRobovacCard();
}

// In German: the card's own words, from i18n/de/aboard2.json.
{
  const lang = await I.useLanguage({ language: "de" }, ["aboard2", "robot2"]);   // robot2: the receivers' words are the Cleanup card's
  await open({ ...READY, runs: [{ id: "rr_7", started: "2026-11-24T18:02:11+00:00", state: "stopped", added: 2, skipped: 0, points_kept: 2, undone: false }] });
  const text = sheet().textContent;
  check("german", lang === "de" && text.includes("Raumortung") && text.includes("In der Station · Akku 87 % (lädt)"), text);
  check("german", btn("Zur Station") && btn("Fahrt starten") && btn("Diese Fahrt rückgängig machen") && text.includes("angehalten"), text);
  check("german", !text.includes("Room location") && !text.includes("Start a run"), text);
  check("german", btn("WLAN beim Saugen erfassen") && text.includes("zählen viel weniger als die im Stillstand") && !text.includes("Collect Wi-Fi"), text);
  await press(btn("Fehler finden"));
  await tick(); await tick();
  const card = all(document.body, "div").find(d => d.className === "ps-robovac-findings");
  check("german", card && card.textContent.includes("Auf der Karte ist er in Kitchen.") && card.textContent.includes("Sein Signal passt 4 m neben der Stelle auf der Karte besser")
    && card.textContent.includes("Seine Platzierung öffnen"), card && card.textContent);
  RC.closeRobovacCard();
  // The tag fallen off, a map made again, repeat visits: in German too (2026-11-27).
  await open({ ...READY, map_check: "map_changed", runs: [{ id: "rr_8", started: "2026-11-27T09:00:00+00:00", state: "beacon_off",
    added: 4, skipped: 0, points_kept: 4, undone: false, left_out: 3, averaged: 2 }] });
  const de = sheet().textContent;
  check("german", de.includes("beendet: der Tag scheint vom Saugroboter abgefallen zu sein")
    && de.includes("Die 3 Stellen, denen sie nicht trauen konnte, wurden weggelassen und kamen nie in die Kalibrierung")
    && de.includes("Ein Saugroboter kann seine Karte verlieren und eine neue anlegen.")
    && de.includes("2 Stellen mit den Besuchen anderer Fahrten an denselben Stellen gemittelt."), de);
  check("german", !de.includes("come off the robovac") && !de.includes("make a new one") && !de.includes("averaged with"), de);
  RC.closeRobovacCard();
  await open({ ...READY, runs: [{ id: "rr_5", started: "2026-11-27T09:00:00+00:00", state: "stopped", added: 3, skipped: 0,
    points_kept: 3, undone: false, held: 2 }] });
  check("german", sheet().textContent.includes("2 Stellen der Fahrt vom 2026-11-27 09:00 UTC hat eine frühere Version von PadSpan zurückgehalten.")
    && sheet().textContent.includes("PadSpan zählt den Tag jetzt als auf dem Saugroboter.") && btn("Hinzufügen") && !btn("Add them"),
    sheet().textContent);
  RC.closeRobovacCard();
  await open({ ...READY, robot: { ...READY.robot, level: "heavy" }, use_change: { add: 3, remove: 0, reweight: 0, old_runs: 0, by_hand: 1, legacy: 2 } });
  check("german", sheet().textContent.includes("1 Stelle, deren Punkt du von Hand gelöscht hast, bleibt draußen.")
    && sheet().textContent.includes("2 Fahrten aus einer früheren Version bleiben, wie sie sind"), sheet().textContent);
  RC.closeRobovacCard();
}

// ── A robot through Home Assistant (2026-11-27; robovac_works.js) ──
await I.useLanguage({ language: "en" }, ["aboard2", "robot2"]);   // back to English after the German case above
const links = () => all(sheet(), "a");
const link = (text) => links().find(a => a.textContent.includes(text));
const press1 = async (a) => { for (const f of (a._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: a }); await tick(); };

// The contract's Valetudo robot (no "driver"): every line of today's card is there, and none of the new parts.
{
  const REST = FIX("status_rest");
  const { hass } = await open(REST);
  const text = sheet().textContent;
  check("rest-unchanged", text.includes("Docked · battery 100 % (charging)") && btn("Start") && btn("Pause") && btn("Dock"), text);
  check("rest-unchanged", text.includes("✓ The robovac's address: http://192.168.1.50") && btn("Change the address or login")
    && text.includes("✓ Its map, imported from Valetudo") && text.includes("✓ The tag on the robovac is heard now by 3 receivers")
    && text.includes("Room location") && btn("Collect Wi-Fi while it cleans") && !btn("Start a run").disabled, text);
  const sel = all(sheet(), "select")[0];
  check("rest-unchanged", sel && sel.children.map(o => o.textContent).join("|") === "All rooms|Kitchen|Hall|Office", sel && sel.children.map(o => o.textContent));
  check("rest-unchanged", !text.includes("How PadSpan reaches the robovac") && !text.includes("What works with this robovac")
    && !text.includes("Through Home Assistant") && !btn("Open in Home Assistant") && all(sheet(), "a").length === 0, text);
  // Read with the Atlas card's answer (the presets to start), nothing else.
  check("rest-unchanged", hass.sent.every(m => m.type === "padspan_ha/vacuum_robot_status" || m.type === "padspan_ha/robot_vacuum_atlas"), hass.sent);
  RC.closeRobovacCard();
  // Today's "ready" status as the tests above have it: the same, line for line.
  await open(READY);
  const ready = sheet().textContent;
  check("rest-unchanged", ready.includes("Docked · battery 87 % (charging)") && ready.includes("✓ The robovac's address: http://192.168.1.50")
    && !ready.includes("How PadSpan reaches") && !ready.includes("What works"), ready);
  RC.closeRobovacCard();
}

// Nothing set up: how PadSpan reaches the robot, both ways; picking one sends vacuum_robot_set {entity} only.
{
  const { hass } = await open(FIX("status_unset"));
  const text = sheet().textContent;
  check("reach", hass.sent[0].rooms === true && text.includes("How PadSpan reaches the robovac") && text.includes("A robovac running Valetudo: its address")
    && text.includes("Any other robovac: through Home Assistant"), text);
  // The address boxes once, under the first way; Room location still says the address is missing.
  check("reach", all(sheet(), "input").filter(i => i.type === "password").length === 1 && text.includes("✗ The robovac's address"), text);
  const sel = all(sheet(), "select").find(s => s.children[0] && s.children[0].textContent === "Pick the robovac in Home Assistant");
  const opts = sel ? sel.children.map(o => o.textContent) : [];
  check("reach", opts.join("|") === "Pick the robovac in Home Assistant|MOVA P10 Pro Ultra · room location runs|Roborock S8 · room location runs"
    + "|Valetudo robot · map and live place|Roomba · card only", opts);
  sel.value = "vacuum.mova_p10"; for (const f of sel._listeners.change || []) f({});
  await press(btn("Use this one"));
  const set = hass.sent.find(m => m.type === "padspan_ha/vacuum_robot_set");
  check("reach", set && set.entity === "vacuum.mova_p10" && Object.keys(set).join() === "type,entity", set);
  RC.closeRobovacCard();
  // Best first, whatever order the list came in.
  const U = FIX("status_unset");
  await open({ ...U, robots: [...U.robots].reverse() });
  const sel2 = all(sheet(), "select").find(s => s.children[0] && s.children[0].textContent === "Pick the robovac in Home Assistant");
  check("reach", sel2 && sel2.children[1].textContent.startsWith("Roborock S8 · room") && sel2.children[3].textContent.startsWith("Valetudo robot")
    && sel2.children[4].textContent.startsWith("Roomba"), sel2 && sel2.children.map(o => o.textContent));
  RC.closeRobovacCard();
  // No vacuum in Home Assistant: only the address.
  await open({ ...U, robots: [] });
  check("reach", sheet().textContent.includes("A robovac running Valetudo: its address") && !sheet().textContent.includes("Any other robovac"), sheet().textContent);
  RC.closeRobovacCard();
}

// Any Home Assistant vacuum: only its own buttons, ✗ rows with why, no run section, no Wi-Fi switch.
{
  const HV = FIX("status_ha_vacuum");
  await open({ ...HV, driver: { ...HV.driver, buttons: { start: true, pause: false, home: true } } });
  check("ha-vacuum", btn("Start") && btn("Dock") && !btn("Pause"), all(sheet(), "button").map(b => b.textContent));
  RC.closeRobovacCard();
  const { hass } = await open(HV);
  const text = sheet().textContent;
  check("ha-vacuum", btn("Start") && btn("Pause") && btn("Dock") && text.includes("Docked · battery 88 %"), text);
  check("ha-vacuum", text.includes("Through Home Assistant: Roomba") && btn("Change") && text.includes("What works with this robovac")
    && text.includes("✓ Start, Pause and Dock") && text.includes("✗ Its map as a floor plan") && text.includes("Its Home Assistant integration has no map PadSpan can read.")
    && text.includes("✗ Room location runs") && text.includes("Its Home Assistant integration cannot send it to a spot.")
    && text.includes("✗ The robovac on the maps") && text.includes("Its Home Assistant integration does not say where the robovac is.")
    && text.includes("Its Home Assistant integration does not report the robovac's Wi-Fi signal."), text);
  check("ha-vacuum", !text.includes("The robovac drives to spots") && !btn("Start a run")
    && !btn("Collect Wi-Fi while it cleans") && !text.includes("How PadSpan reaches the robovac") && !text.includes("The robovac's address"), text);
  check("ha-vacuum", btn("Open in Home Assistant"), "its own card in Home Assistant");
  await press(btn("Dock"));
  check("ha-vacuum", hass.sent.some(m => m.type === "padspan_ha/vacuum_robot_control" && m.action === "home"), hass.sent);
  await press(btn("Change"));
  check("ha-vacuum", hass.sent.some(m => m.type === "padspan_ha/vacuum_robot_set" && m.entity === "" && Object.keys(m).join() === "type,entity"), hass.sent);
  RC.closeRobovacCard();
  // Home Assistant says unavailable: said in its words.
  await open({ ...FIX("status_ha_vacuum"), state: { status: null, error: "unavailable", text: "unavailable" } });
  check("ha-vacuum", sheet().textContent.includes("Home Assistant says the robovac is unavailable."), sheet().textContent);
  RC.closeRobovacCard();
  // A refusal through it, in words (robot_busy from vacuum_robot_control).
  const busy = Object.assign(new Error("busy"), { code: "robot_busy" });
  const { toasts } = await open(FIX("status_ha_vacuum"), true, [], false, (m) => (m.type === "padspan_ha/vacuum_robot_control" ? busy : null));
  await press(btn("Start"));
  check("ha-vacuum", toasts.some(([m, bad]) => bad && m === "The robovac is busy (cleaning, paused or on its way home): let it finish or dock it first."), toasts);
  RC.closeRobovacCard();
}

// The Dreame family, ready: every row, the cloud note, the "Map data" hint with its device link, runs on PadSpan's
// own line-up, and the one-time OK resent with ok_untested.
{
  const D = FIX("status_dreame");
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return true; };
  const untested = Object.assign(new Error("untested"), { code: "untested" });
  const { hass, toasts } = await open(D, true, [], false, (m) => (m.type === "padspan_ha/vacuum_run_start" && !m.ok_untested ? untested : null));
  const text = sheet().textContent;
  check("dreame-ready", text.includes("Docked · battery 96 %") && !text.includes("(charging)") && btn("Start") && btn("Pause") && btn("Dock"), text);
  check("dreame-ready", text.includes("Through Home Assistant: MOVA P10 Pro Ultra") && text.includes("✓ Its map as a floor plan")
    && text.includes("✓ The robovac on the maps") && text.includes("✓ Room location runs") && text.includes("→ Find mistakes")
    && text.includes("After its first room location run") && text.includes("✗ Wi-Fi at each stop") && text.includes("✗ Wi-Fi while it cleans"), text);
  check("dreame-ready", text.includes("Its map and place come through its maker's cloud, about every 10 s. PadSpan reads them from Home Assistant and sends nothing to any cloud itself.")
    && text.includes("A schedule in the maker's app can still start the robovac during a run; the run then ends."), text);
  const hint = link("turn on its \"Map data\" camera");
  check("dreame-ready", hint && hint.href === "/config/devices/device/5f0c1d2e", hint && hint.href);
  check("dreame-ready", text.includes("Room location") && text.includes("✓ Its map, imported from its map camera")
    && !text.includes("The robovac's address") && !btn("Collect Wi-Fi while it cleans"), text);
  const sel = all(sheet(), "select")[0];
  check("dreame-ready", sel && sel.children.map(o => o.textContent).join("|") === "All rooms|Kitchen|Hall" && btn("Start a run").disabled === false, sel && sel.children.map(o => o.textContent));
  sel.value = "Hall"; for (const f of sel._listeners.change || []) f({});
  await press(btn("Start a run"));
  const starts = hass.sent.filter(m => m.type === "padspan_ha/vacuum_run_start");
  check("dreame-ready", starts.length === 2 && starts[0].room === "Hall" && !("ok_untested" in starts[0])
    && starts[1].room === "Hall" && starts[1].ok_untested === true && toasts.some(([m]) => m === "Run started: 9 spots"), { starts, toasts });
  check("dreame-ready", /^PadSpan has not driven a robovac of this kind itself yet\./.test(asked || "") && /Start\?\n\nSome robovacs of this kind reach a spot by cleaning a 10 cm square/.test(asked || ""), asked);
  RC.closeRobovacCard();
  // Answered No: nothing more sent, no toast.
  globalThis.confirm = () => false;
  const { hass: h2, toasts: t2 } = await open(D, true, [], false, (m) => (m.type === "padspan_ha/vacuum_run_start" && !m.ok_untested ? untested : null));
  await press(btn("Start a run"));
  check("dreame-ready", h2.sent.filter(m => m.type === "padspan_ha/vacuum_run_start").length === 1 && t2.length === 0, { sent: h2.sent, t2 });
  RC.closeRobovacCard();
  // Roborock: the same question without the Dreame sentence.
  globalThis.confirm = (q) => { asked = q; return true; };
  const R = FIX("status_roborock_no_rcm");
  await open({ ...R, link: { ...R.link, map: true, on: true }, tag: D.tag, robot: { ...R.robot, level: "off" }, rooms: ["Kitchen"] }, true, [], false,
    (m) => (m.type === "padspan_ha/vacuum_run_start" && !m.ok_untested ? untested : null));
  await press(btn("Start a run"));
  check("dreame-ready", /Start\?$/.test(asked || "") && !/10 cm square/.test(asked || ""), asked);
  RC.closeRobovacCard();
  // A run through Home Assistant taken over: the maker's app, never a Valetudo timer.
  await open({ ...D, runs: [{ id: "rr_5", started: "2026-11-27T09:00:00+00:00", state: "taken_over", via: "dreame", added: 0, skipped: 0, points_kept: 0, undone: false }] });
  check("dreame-ready", sheet().textContent.includes("ended: someone, or a schedule in the maker's app, took the robovac over") && !sheet().textContent.includes("Valetudo timer"), sheet().textContent);
  RC.closeRobovacCard();
  // No map imported yet: its own words, and Start waits.
  await open({ ...D, link: { ...D.link, map: false, on: false }, rooms: undefined });
  check("dreame-ready", sheet().textContent.includes("✗ Its map: import it from its map camera on the Mapping tab (Import from a robovac)") && btn("Start a run").disabled, sheet().textContent);
  RC.closeRobovacCard();
  globalThis.confirm = () => true;
}

// A robovac that goes to each spot in its camera patrol (2026-12-15: the owner's P10 spoke at volume 0): said before a
// run; while its spoken message is on, Turn it off, which turns that one switch off, and only when pressed.
{
  const D = FIX("status_dreame");
  const P = { ...D, driver: { ...D.driver, notes: [...D.driver.notes, { code: "patrol", s: null }] } };
  const vac = D.driver.entity_id, sw = "switch.mova_p10_streaming_voice_prompt";
  const withSwitch = (on) => {
    const h = fakeHass(P);
    h.calls = [];
    h.entities = { [vac]: { entity_id: vac, device_id: "dev1" },
      [sw]: { entity_id: sw, device_id: "dev1", translation_key: "streaming_voice_prompt" } };
    h.devices = { dev1: { name: "MOVA P10" } };
    h.states = { [vac]: { state: "docked", attributes: { friendly_name: "MOVA P10" } },
      [sw]: { state: on ? "on" : "off", attributes: { friendly_name: "MOVA P10 Streaming voice prompt" } } };
    h.callService = async (domain, service, data) => { h.calls.push([domain, service, data]); };
    return h;
  };
  let hass = withSwitch(true);
  const toasts = [];
  RC.openRobovacCard({ hass, toast: (m, bad) => toasts.push([m, !!bad]) }, { lines: [] });
  await tick(); await tick();
  let text = sheet().textContent;
  check("patrol", text.includes("This robovac reaches each spot of a run in its camera patrol, and that patrol may speak out loud, even with its volume at 0.")
    && text.includes("Its setting Streaming voice prompt is on: that is what speaks.")
    && text.includes("It goes to each spot of a room location run in its camera patrol, which may speak out loud whatever its volume."), text);
  check("patrol", hass.calls.length === 0, hass.calls);                     // nothing changed by itself
  await press(btn("Turn it off"));
  check("patrol", hass.calls.length === 1 && hass.calls[0][0] === "switch" && hass.calls[0][1] === "turn_off"
    && hass.calls[0][2].entity_id === sw, hass.calls);
  check("patrol", toasts.some(([m]) => m === "Turned off: Streaming voice prompt"), toasts);
  RC.closeRobovacCard();
  hass = withSwitch(false);                                                 // off: still said, no button
  RC.openRobovacCard({ hass, toast: () => {} }, { lines: [] });
  await tick(); await tick();
  text = sheet().textContent;
  check("patrol", text.includes("may speak out loud, even with its volume at 0") && !btn("Turn it off"), text);
  RC.closeRobovacCard();
  // A robovac that doesn't go by its camera patrol (the fixture's as it is, and one running Valetudo): nothing new.
  for (const st of [D, READY]) {
    await open(st);
    check("patrol", !sheet().textContent.includes("camera patrol") && !btn("Turn it off"), sheet().textContent);
    RC.closeRobovacCard();
  }
}

// The Dreame robot with no map in Home Assistant yet: the step, linked to its device page; and the refusal's words.
{
  const D = FIX("status_dreame");
  const rows = D.driver.rows.map(r => (r.feature === "map" ? { ...r, state: "step", why: "map_not_ready", link: D.driver.device_url }
    : r.feature === "live" || r.feature === "runs" ? { ...r, state: "step", why: "map_not_ready", link: D.driver.device_url, note: null } : r));
  await open({ ...D, driver: { ...D.driver, rows }, link: { ...D.link, map: false, on: false }, rooms: undefined });
  const text = sheet().textContent;
  const a = link("Its map is not in Home Assistant yet");
  check("dreame-not-ready", text.includes("→ Its map as a floor plan") && a && a.href === "/config/devices/device/5f0c1d2e"
    && text.split("Its map is not in Home Assistant yet").length === 2, { text, href: a && a.href });
  // Following it leaves through Home Assistant's own router and closes the card.
  const pushed = [];
  globalThis.history = { pushState: (_s, _t, p) => pushed.push(p) };
  const fired = [];
  const oldDispatch = globalThis.window.dispatchEvent;
  globalThis.window.dispatchEvent = (e) => { fired.push(e.type); return true; };
  await press1(a);
  globalThis.window.dispatchEvent = oldDispatch;
  check("dreame-not-ready", pushed[0] === "/config/devices/device/5f0c1d2e" && fired.includes("location-changed") && !sheet(), { pushed, fired });
  // The preview's refusal (ws_vacuum.py map_not_ready), said plainly.
  const nm = Object.assign(new Error("no map"), { code: "map_not_ready" });
  const { toasts } = await open(D, true, [], false, (m) => (m.type === "padspan_ha/vacuum_robot_control" ? nm : null));
  await press(btn("Pause"));
  check("dreame-not-ready", toasts.some(([m]) => m === "The robovac has no map yet: let it finish a mapping run in its app, then read its camera again."), toasts);
  RC.closeRobovacCard();
}

// A robot running Valetudo over MQTT: "Use {url}" sends its address, once; the import step goes to the Mapping tab.
{
  const M = FIX("status_mqtt_suggest");
  const { hass } = await open(M);
  const text = sheet().textContent;
  const use = btn("Use http://valetudo-robot.local");
  check("mqtt-suggest", use && all(sheet(), "button").filter(b => b.textContent === "Use http://valetudo-robot.local").length === 1
    && text.split("For runs, Wi-Fi, Beacon readings and naming its rooms, use its own address:").length === 2 && text.includes("→ Beacon improvement program"), text);
  // Naming its rooms: no editing over MQTT, so one row, its address the step (brief 2026-12-05 item 2).
  check("mqtt-suggest", text.includes("→ Naming its rooms from your floor plan") && !all(sheet(), "div").some(d => d.getAttribute && d.getAttribute("data-robovac") === "setup"), text);
  check("mqtt-suggest", text.includes("→ Room location runs") && text.includes("→ Wi-Fi at each stop") && !text.includes("The robovac drives to spots"), text);
  await press(use);
  const set = hass.sent.find(m => m.type === "padspan_ha/vacuum_robot_set");
  check("mqtt-suggest", set && set.url === "http://valetudo-robot.local" && Object.keys(set).join() === "type,url", set);
  const imp = link("Import its map from camera.valetudo_robot_map_data: Mapping → Layout → Import from a robovac");
  check("mqtt-suggest", imp && imp.href === "/padspan-ha?view=maps&tab=rooms" && links().filter(a => a.textContent.startsWith("Import its map from")).length === 1
    && text.includes("→ Its map as a floor plan") && text.includes("→ The robovac on the maps"), imp && imp.href);
  // From the Mapping tab, the host's own way there (api.openImport), not a page load.
  let opened = 0;
  RC.closeRobovacCard();
  await open(M, true, [], false, null, { openImport: () => { opened += 1; } });
  const pushed = [];
  globalThis.history = { pushState: (_s, _t, p) => pushed.push(p) };
  await press1(link("Import its map from"));
  check("mqtt-suggest", opened === 1 && pushed.length === 0 && !sheet(), { opened, pushed });
  // Roborock without Roborock Custom Map: the HACS page, in a new tab, said once.
  await open(FIX("status_roborock_no_rcm"));
  const h = link("Its map needs Roborock Custom Map, from HACS");
  check("mqtt-suggest", h && h.href.startsWith("https://my.home-assistant.io/redirect/hacs_repository/?owner=Python-roborock&repository=RoborockCustomMap")
    && h.target === "_blank" && h.rel === "noopener noreferrer" && links().filter(a => a.textContent.includes("Roborock Custom Map")).length === 1, h && h.href);
  RC.closeRobovacCard();
}

// A Roborock through Home Assistant's own integration, as the backend words it (robot_ha.HaVacuumDriver.rows,
// tests/test_robot_parity.py, 2026-12-06): without Roborock Custom Map, its map row the HACS hint and its place ✗; with
// it, its map imported from that integration's image, its place still ✗ (that image never says where the robot is).
{
  const R = FIX("status_roborock_no_rcm");
  const no = (r, why) => ({ ...r, state: "no", why, link: null });
  const rows = R.driver.rows.map(r => (r.feature === "live" ? no(r, "no_position_in_ha")
    : r.feature === "runs" || r.feature === "find" ? no(r, "no_goto_in_ha") : r));
  const drv = { ...R.driver, kind: "ha_vacuum", tier: "card", can_run: false, notes: [], refresh_s: null, rows };
  await open({ ...R, driver: { ...drv, camera: "image.roborock_s8_home" }, segments: [] });
  let text = sheet().textContent;
  const h = link("Its map needs Roborock Custom Map, from HACS");
  check("roborock-map", h && h.href === R.driver.rows[1].link && h.target === "_blank" && text.includes("→ Its map as a floor plan")
    && text.includes("✗ The robovac on the mapsIts Home Assistant integration does not say where the robovac is.")
    && !text.includes("Its Home Assistant integration has no map PadSpan can read.") && !text.includes("→ The robovac on the maps"), text);
  RC.closeRobovacCard();
  const map = { feature: "map", state: "step", why: "import_map", link: "padspan:import", note: null };
  await open({ ...R, driver: { ...drv, camera: "image.roborock_s8_home_custom", rows: rows.map(r => (r.feature === "map" ? map : r)) }, segments: [] });
  text = sheet().textContent;
  const imp = link("Import its map from image.roborock_s8_home_custom: Mapping → Layout → Import from a robovac");
  check("roborock-map", imp && imp.href === "/padspan-ha?view=maps&tab=rooms" && !text.includes("Roborock Custom Map, from HACS")
    && text.includes("✗ The robovac on the maps"), text);
  RC.closeRobovacCard();
}

// A robot through Home Assistant whose map is not the one imported any more: the start's refusal, worded.
{
  const D = FIX("status_dreame");
  await open({ ...D, map_check: "map_unknown" });
  const text = sheet().textContent;
  check("ha-map-unknown", text.includes("✗ PadSpan cannot tell whether the robovac's map is still the one imported: import its map again.")
    && btn("Start a run").disabled, text);
  RC.closeRobovacCard();
  for (const [code, words] of [["map_saved_frame", "That is one of its saved maps"], ["map_other_robot", "Its map was imported from another robovac's camera"],
    ["no_runs", "cannot do room location runs"], ["no_entity", "Pick the robovac in Home Assistant first."],
    ["not_charging", "A room location run needs the robovac charging on its dock: check that the dock has power and the robovac sits on it."],
    ["battery_low_run", "A room location run needs the robovac at 40 % or more: let it charge on its dock first."],
    ["robot_silent", "The robovac has sent nothing new for a few minutes while Home Assistant says it is moving"],
    ["no_map", "Import the robovac's map from its map camera first."]]) {
    const e = Object.assign(new Error(code), { code });
    const { toasts } = await open(D, true, [], false, (m) => (m.type === "padspan_ha/vacuum_run_start" ? e : null));
    await press(btn("Start a run"));
    check("ha-map-unknown", toasts.some(([m, bad]) => bad && m.includes(words)), { code, toasts });
    RC.closeRobovacCard();
  }
  // A robot running Valetudo keeps its own no_map words.
  const e = Object.assign(new Error("no_map"), { code: "no_map" });
  const { toasts } = await open(READY, true, [], false, (m) => (m.type === "padspan_ha/vacuum_run_start" ? e : null));
  await press(btn("Start a run"));
  check("ha-map-unknown", toasts.some(([m]) => m === "Import the robovac's map from Valetudo first."), toasts);
  RC.closeRobovacCard();
}

// A Dreame robot that has gone quiet while it should be moving (contract §3.5): its state says so, and Start waits.
{
  const D = FIX("status_dreame");
  await open({ ...D, state: { error: "robot_silent", text: "The robovac has sent nothing new for 3 minutes while Home Assistant says it is moving" } });
  const text = sheet().textContent;
  check("silent", text.includes("The robovac has sent nothing new for a few minutes while Home Assistant says it is moving: it may be off, stuck or out of battery.")
    && btn("Start a run").disabled && text.includes("What works with this robovac"), text);
  RC.closeRobovacCard();
}

// A wall: the robot's controls, through Home Assistant too, and none of its setup; not an administrator: nothing read.
{
  await open(FIX("status_dreame"), true, [], true);
  const text = sheet().textContent;
  check("wall-new", text.includes("Docked · battery 96 %") && !text.includes("What works") && !text.includes("Through Home Assistant")
    && all(sheet(), "a").length === 0 && all(sheet(), "select").length === 0 && btn("Dock") && !btn("Change"), text);
  RC.closeRobovacCard();
  await open(FIX("status_unset"), true, [], true);
  check("wall-new", !sheet().textContent.includes("How PadSpan reaches") && all(sheet(), "input").length === 0 && all(sheet(), "select").length === 0, sheet().textContent);
  RC.closeRobovacCard();
  const { hass } = await open(FIX("status_dreame"), false);
  check("not-admin-new", hass.sent.length === 0 && !sheet().textContent.includes("What works"), hass.sent);
  RC.closeRobovacCard();
}

// In German: the robot group's words, beside the card's own.
{
  const lang = await I.useLanguage({ language: "de" }, ["aboard2", "robot"]);
  await open(FIX("status_dreame"));
  const de = sheet().textContent;
  check("german-ha", lang === "de" && de.includes("Über Home Assistant: MOVA P10 Pro Ultra") && de.includes("Was mit diesem Saugroboter geht")
    && de.includes("✓ Seine Karte als Grundriss") && de.includes("✗ WLAN an jedem Halt") && de.includes("Seine Integration in Home Assistant meldet das WLAN-Signal des Saugroboters nicht.")
    && de.includes("etwa alle 10 s") && de.includes("Raumortung") && btn("Zur Station") && btn("Ändern"), de);
  check("german-ha", !de.includes("What works") && !de.includes("Through Home Assistant") && !de.includes("maker's cloud"), de);
  RC.closeRobovacCard();
  await open(FIX("status_unset"));
  const un = sheet().textContent;
  check("german-ha", un.includes("Wie PadSpan den Saugroboter erreicht") && un.includes("Jeder andere Saugroboter: über Home Assistant")
    && all(sheet(), "option").some(o => o.textContent === "MOVA P10 Pro Ultra · Raumortungsfahrten") && btn("Diesen nehmen"), un);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["aboard2", "robot"]);
}

// ── Cleaning presets (WP11, the owner, 2026-11-27): set up here by an administrator, started by anyone from the Atlas's
// robot card (robovac_atlas.js) ──
const boxes = () => all(sheet(), "input").filter(i => i.type === "checkbox");
const tickRoom = (key) => { const cb = boxes().find(i => i.getAttribute("data-room") === key); cb.checked = true; for (const f of cb._listeners.change || []) f({}); };
const nameBox = () => all(sheet(), "input").find(i => i.getAttribute("data-robovac") === "preset-name");
const typeName = (v) => { const n = nameBox(); n.value = v; for (const f of n._listeners.input || []) f({}); };
const presetRow = (id) => all(sheet(), "div").find(d => d.getAttribute && d.getAttribute("data-preset") === id);
const sets = (h) => h.sent.filter(m => m.type === "padspan_ha/vacuum_robot_set");
// What the card reads after the first answer: no rooms asked, so no segments and no zone rooms (ws_vacuum.py).
const later = (s) => { const o = JSON.parse(JSON.stringify(s)); delete o.segments; delete o.zone_rooms; delete o.rooms; delete o.map_check; return o; };
const replay = (first, next) => { let n = 0; return () => (n++ === 0 ? first : next); };

{
  const REST = FIX("status_rest");
  const { hass, toasts } = await open(replay(REST, later(REST)));
  const text = sheet().textContent;
  check("presets-edit", text.includes("Cleaning presets") && text.includes("Anyone at a screen with Robovac ticked in its ⋯ list can start these with a tap. Full house is always there, and asks first."), text);
  check("presets-edit", presetRow("p_1a2b3c") && presetRow("p_1a2b3c").textContent === "Kitchen + hall— Kitchen, HallDelete" && btn("Delete"),
    presetRow("p_1a2b3c") && presetRow("p_1a2b3c").textContent);
  // One box per robot room, named by your room, the robot's own name beside it where it differs.
  const labels = all(sheet(), "label").map(l => l.textContent);
  check("presets-edit", JSON.stringify(labels) === JSON.stringify(["Kitchen", "HallRoom 17", "OfficeStudy"]) && text.includes("New preset")
    && !text.includes("cleaned as zones"), labels);
  // Nothing typed, nothing ticked: said, nothing sent.
  await press(btn("Save presets"));
  typeName("Morning");
  await press(btn("Save presets"));
  check("presets-edit", sets(hass).length === 0 && toasts.map(x => x[0]).join("|") === "Give the preset a name.|Pick at least one room.", toasts);
  // Two of its rooms ticked and saved: the whole list goes, the new preset's rooms as {id, name, area} from the robot's
  // map (brief 2026-12-05 item 7: a start holds each to its name and floor); the one saved before as it was.
  tickRoom("16");
  tickRoom("18");
  await press(btn("Save presets"));
  const saved = sets(hass)[0];
  check("presets-edit", saved && Object.keys(saved).join() === "type,presets" && JSON.stringify(saved.presets) === JSON.stringify([
    { id: "p_1a2b3c", name: "Kitchen + hall", segments: [{ id: "16", name: "Kitchen" }, { id: "17", name: "Room 17" }] },
    { name: "Morning", segments: [{ id: "16", name: "Kitchen", area: 15.8 }, { id: "18", name: "Study", area: 9.6 }] }]) && toasts.some(x => x[0] === "Presets saved" && !x[1]), { saved, toasts });
  // The next reads carry no segments: the editor is still drawn from the card's own copy, the boxes empty again.
  await tick(); await tick();
  check("presets-edit", hass.sent.filter(m => m.type === "padspan_ha/vacuum_robot_status").length >= 2 && boxes().length === 3
    && boxes().every(b => !b.checked) && nameBox().value === "", { n: boxes().length, sent: hass.sent.map(m => m.type) });
  // Delete sends the list without it.
  await press(btn("Delete"));
  check("presets-edit", JSON.stringify(sets(hass)[1].presets) === "[]", sets(hass)[1]);
  RC.closeRobovacCard();
  // Not on a wall, and nothing at all for someone who is not an administrator.
  await open(REST, true, [], true);
  check("presets-edit", !sheet().textContent.includes("Cleaning presets") && boxes().length === 0, sheet().textContent);
  RC.closeRobovacCard();
  const na = await open(REST, false);
  check("presets-edit", na.hass.sent.length === 0 && !sheet().textContent.includes("Cleaning presets"), na.hass.sent);
  RC.closeRobovacCard();
}

{
  const REST = FIX("status_rest");
  // A robot that cannot clean single rooms from here: Full house only, no editor.
  await open({ ...REST, presets: { can_start: true, can_rooms: false, list: [] } });
  check("presets-no-rooms", sheet().textContent.includes("This robovac can't clean single rooms from here: only Full house is offered.")
    && boxes().length === 0 && !btn("Save presets"), sheet().textContent);
  RC.closeRobovacCard();
  // Its rooms not read yet, and no zones to offer instead (contracts §20.1: with can_zones, zones are offered): said so.
  const noSegs = JSON.parse(JSON.stringify(REST)); delete noSegs.segments; delete noSegs.zone_rooms;
  noSegs.presets = { ...noSegs.presets, can_zones: false };
  await open(noSegs);
  check("presets-no-rooms", sheet().textContent.includes("Its rooms come from the robovac's map: open this card again once the robovac's map is read.")
    && boxes().length === 0 && !btn("Save presets"), sheet().textContent);
  RC.closeRobovacCard();
  // Nothing that can start: no presets part at all.
  await open(FIX("status_unset"));
  check("presets-no-rooms", !sheet().textContent.includes("Cleaning presets"), sheet().textContent);
  RC.closeRobovacCard();
}

{
  // The robot's map lost a room since the preset was saved: struck through, and still so after the reads without rooms.
  const REST = FIX("status_rest");
  const first = { ...REST, segments: REST.segments.filter(s => s.id !== "17") };
  await open(replay(first, later(first)));
  const row = () => presetRow("p_1a2b3c");
  const gone = () => all(row(), "span").filter(s => s.style.getPropertyValue("text-decoration") === "line-through").map(s => s.textContent);
  const a = gone(), at = row().textContent;
  await tick(); await tick(); await tick();
  const b = gone(), bt = row().textContent;
  check("presets-stale", JSON.stringify(a) === JSON.stringify(["Room 17"]) && at.includes("(gone from the robovac's map)")
    && JSON.stringify(b) === JSON.stringify(a) && bt === at, { a, b, at, bt });
  RC.closeRobovacCard();
  // No segments known yet: nothing is marked.
  const noSegs = JSON.parse(JSON.stringify(REST)); delete noSegs.segments;
  await open(noSegs);
  check("presets-stale", !row().textContent.includes("(gone") && row().textContent.includes("Kitchen, Room 17"), row().textContent);
  RC.closeRobovacCard();
}

{
  // A robot through Home Assistant with its own room cleaning (a Roborock; can_areas, 2026-12-01): a preset is your
  // rooms that are Home Assistant's areas, any floor, and the card says the robot's rooms must be tied to them there.
  const HA = FIX("status_ha_vacuum");
  const AR = { ...HA, presets: { ...HA.presets, can_areas: true, list: [{ id: "p_0a0b0c", name: "Downstairs", rooms: ["Kitchen", "Den"] }] },
    zone_rooms: ["Hall", "Kitchen"] };
  const { hass } = await open(replay(AR, later(AR)));
  const text = sheet().textContent;
  // Its rooms are your rooms tied to one of the robot's rooms in Home Assistant (brief 2026-12-05 item 3); a saved
  // preset's room no longer tied is struck through, and nothing is proposed where nothing is (no area_map).
  check("presets-areas", text.includes("A preset is cleaned through Home Assistant's own room cleaning, so its rooms are your rooms tied to one of the robovac's rooms there.")
    && text.includes("Its rooms") && !text.includes("cleaned as zones") && !text.includes("only Full house is offered")
    && presetRow("p_0a0b0c").textContent.includes("(not tied to any of the robovac's rooms in Home Assistant)")
    && !text.includes("Its rooms in Home Assistant") && !btn("Tie them in Home Assistant"), text);
  typeName("Front"); tickRoom("Hall");
  await press(btn("Save presets"));
  check("presets-areas", JSON.stringify(sets(hass)[0].presets) === JSON.stringify([
    { id: "p_0a0b0c", name: "Downstairs", rooms: ["Kitchen", "Den"] }, { name: "Front", rooms: ["Hall"] }]), sets(hass)[0]);
  RC.closeRobovacCard();
  // None of your rooms tied yet and nothing PadSpan can propose: said, with where to tie them; no new preset to make.
  await open({ ...AR, zone_rooms: [] });
  check("presets-areas", sheet().textContent.includes("None of your rooms is tied to one of the robovac's rooms in Home Assistant yet: in Home Assistant, open the robovac, then Clean areas, to tie them.")
    && !btn("Save presets"), sheet().textContent);
  RC.closeRobovacCard();
}

{
  // The ties PadSpan proposes for the robot's rooms in Home Assistant not tied yet (ws_robot_areas.py; the owner,
  // 2026-12-06: written only once the owner confirms): each ticked, untick one, then the press asks once more with
  // every tie it writes, and only a yes sends robot_area_map with confirm and the ties still ticked.
  const HA = FIX("status_ha_vacuum");
  const TIES = [{ segment_id: "1_18", segment: "garage", group: "Main", area_id: "garage", area: "Garage", by: "name" },
    { segment_id: "3", segment: "Room 3", group: null, area_id: "pantry", area: "Pantry", by: "map" }];
  const AR = { ...HA, presets: { ...HA.presets, can_areas: true, list: [] }, zone_rooms: [], area_map: { ties: TIES } };
  const AFTER = { ...AR, zone_rooms: ["Garage"], area_map: { ties: [TIES[1]] } };
  const quiet = (x) => { const o = later(x); delete o.area_map; return o; };      // the reads without the rooms
  let asked = [], answer = false;
  const { hass, toasts } = await open(replay(AR, quiet(AR)), true, undefined, false, null,
    { ask: async (q, yes) => { asked.push([q, yes]); return answer; } });
  const orig = hass.callWS;
  hass.callWS = async (msg) => (msg.type === "padspan_ha/robot_area_map" ? (hass.sent.push(msg), AFTER) : orig(msg));
  const tieBoxes = () => all(sheet(), "input").filter(i => i.getAttribute("data-tie"));
  const wrote = () => hass.sent.filter(m => m.type === "padspan_ha/robot_area_map");
  let text = sheet().textContent;
  check("presets-area-ties", text.includes("Its rooms in Home Assistant")
    && text.includes("Home Assistant cleans one of your rooms only through the robovac's rooms tied to it there. These aren't tied yet, and PadSpan matched them to your areas: untick any that's wrong, then tie them in Home Assistant.")
    && text.includes("None of your rooms is tied to one of the robovac's rooms in Home Assistant yet.") && !text.includes("then Clean areas, to tie them")
    && !text.includes("Pantry is") && !text.includes("split"), text);
  const labs = all(sheet(), "label").filter(l => all(l, "input").some(i => i.getAttribute("data-tie"))).map(l => l.textContent);
  check("presets-area-ties", JSON.stringify(labs) === JSON.stringify(["garage → GarageMain", "Room 3 → Pantry(matched on its map)"])
    && tieBoxes().every(b => b.checked), labs);
  // A No sends nothing.
  await press(btn("Tie them in Home Assistant"));
  check("presets-area-ties", wrote().length === 0 && asked.length === 1 && asked[0][1] === "Tie them"
    && asked[0][0] === "Tie these in Home Assistant?\n\ngarage → Garage\nRoom 3 → Pantry\n\nHome Assistant keeps them with the robovac, and you can change them there: open the robovac, then Clean areas.", asked);
  // One unticked (kept while the card is drawn again), then a yes: only the other is sent, with the confirm.
  const off = tieBoxes().find(b => b.getAttribute("data-tie") === "3\u0000pantry");
  off.checked = false; for (const f of off._listeners.change || []) f({});
  await tick(); await tick();
  check("presets-area-ties", tieBoxes().length === 2 && !tieBoxes().find(b => b.getAttribute("data-tie") === "3\u0000pantry").checked, tieBoxes().map(b => b.checked));
  answer = true;
  await press(btn("Tie them in Home Assistant"));
  await tick(); await tick();
  check("presets-area-ties", wrote().length === 1 && JSON.stringify(wrote()[0]) === JSON.stringify(
    { type: "padspan_ha/robot_area_map", ties: [{ segment_id: "1_18", area_id: "garage" }], confirm: true })
    && asked[1][0].includes("garage → Garage") && !asked[1][0].includes("Pantry"), { sent: wrote(), asked });
  // Its answer kept: Garage is one of its rooms now, and only the one left is offered, after the reads without rooms too.
  await tick(); await tick(); await tick();
  text = sheet().textContent;
  check("presets-area-ties", toasts.some(x => x[0] === "Tied 1 room in Home Assistant" && !x[1])
    && JSON.stringify(tieBoxes().map(b => b.getAttribute("data-tie"))) === JSON.stringify(["3\u0000pantry"]) && tieBoxes()[0].checked
    && boxes().some(b => b.getAttribute("data-room") === "Garage"), { text, toasts });
  // Nothing ticked: said, nothing sent.
  const last = tieBoxes()[0]; last.checked = false; for (const f of last._listeners.change || []) f({});
  await press(btn("Tie them in Home Assistant"));
  check("presets-area-ties", wrote().length === 1 && toasts.some(x => x[0] === "Pick at least one room." && x[1]), toasts);
  RC.closeRobovacCard();
  // In German.
  await I.useLanguage({ language: "de" }, ["aboard2", "robot"]);
  await open(AR);
  const de = sheet().textContent;
  check("presets-area-ties", de.includes("Seine Räume in Home Assistant") && btn("In Home Assistant zuordnen") && de.includes("(über seine Karte zugeordnet)")
    && !de.includes("Its rooms in Home Assistant"), de);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["aboard2", "robot"]);
}

{
  // The owner's P10 today: its map has no rooms of its own, so a preset is your rooms on its floor, cleaned as zones.
  const Z = FIX("status_dreame_zones");
  const { hass } = await open(replay(Z, later(Z)));
  const text = sheet().textContent;
  check("presets-zones", text.includes("This robovac's map has no rooms of its own, so a preset is cleaned as zones drawn from your rooms on the floor it is linked to.")
    && text.includes("Its rooms (cleaned as zones drawn from your rooms)") && presetRow("p_0d1e2f").textContent === "Kitchen + dining— Kitchen, DiningDelete", text);
  check("presets-zones", JSON.stringify(all(sheet(), "label").map(l => l.textContent)) === JSON.stringify(Z.zone_rooms), all(sheet(), "label").map(l => l.textContent));
  typeName("Front"); tickRoom("Entry"); tickRoom("Powder room");
  await press(btn("Save presets"));
  check("presets-zones", JSON.stringify(sets(hass)[0].presets) === JSON.stringify([
    { id: "p_0d1e2f", name: "Kitchen + dining", rooms: ["Kitchen", "Dining"] }, { name: "Front", rooms: ["Entry", "Powder room"] }]), sets(hass)[0]);
  await tick(); await tick();
  check("presets-zones", boxes().length === Z.zone_rooms.length, boxes().length);
  RC.closeRobovacCard();
  // A room gone from the floor: struck through.
  await open({ ...Z, zone_rooms: ["Kitchen", "Entry"] });
  check("presets-zones", presetRow("p_0d1e2f").textContent.includes("(no longer one of this floor's rooms)")
    && all(presetRow("p_0d1e2f"), "span").some(s => s.textContent === "Dining" && s.style.getPropertyValue("text-decoration") === "line-through"), presetRow("p_0d1e2f").textContent);
  RC.closeRobovacCard();
  // Zones offered but the floor's rooms not known (no link to a floor): said so, no editor.
  const noFloor = JSON.parse(JSON.stringify(Z)); delete noFloor.zone_rooms;
  await open(noFloor);
  check("presets-zones", sheet().textContent.includes("Its rooms come from the floor the robovac is linked to: link the robovac's map to a floor first.")
    && boxes().length === 0, sheet().textContent);
  RC.closeRobovacCard();
  // Its own rooms win when it has some: the same robot with segments edits them, never zones.
  const own = await open({ ...Z, segments: [{ id: "3", name: "Kitchen", room: "Kitchen" }] });
  check("presets-zones", !sheet().textContent.includes("cleaned as zones drawn") && JSON.stringify(all(sheet(), "label").map(l => l.textContent)) === '["Kitchen"]', sheet().textContent);
  // Its rooms carry no floor (a robot through Home Assistant): saved with area null, so a start holds them to their
  // names alone (brief 2026-12-05 item 7).
  typeName("Cook"); tickRoom("3");
  await press(btn("Save presets"));
  check("presets-zones", JSON.stringify(sets(own.hass)[0].presets[1]) === JSON.stringify({ name: "Cook", segments: [{ id: "3", name: "Kitchen", area: null }] }), sets(own.hass)[0]);
  RC.closeRobovacCard();
}

{
  const lang = await I.useLanguage({ language: "de" }, ["aboard2", "robot"]);
  await open(FIX("status_dreame_zones"));
  const de = sheet().textContent;
  check("presets-german", lang === "de" && de.includes("Reinigungs-Presets") && de.includes("Neues Preset") && btn("Presets speichern") && btn("Löschen")
    && de.includes("Seine Räume (als Zonen aus deinen Räumen gereinigt)") && !de.includes("Cleaning presets"), de);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["aboard2", "robot"]);
}

// The robot's map moved since it was linked (a new map): the card offers to re-fit it, on the Mapping tab, where the
// block reads the robot's map again for its floor (robovac_link.js; panel.js ?robot=refit). Never on a wall.
{
  for (const [st, code] of [[READY, "map_changed"], [FIX("status_dreame"), "map_unknown"], [FIX("status_dreame"), "map_changed"]]) {
    await open({ ...st, map_check: code });
    const a = link("Re-fit its map to its floor: Mapping → Layout → Import from a robovac");
    check("refit", a && a.href === "/padspan-ha?view=maps&tab=rooms&robot=refit" && a.getAttribute("data-robovac") === "refit"
      && links().filter(x => x.getAttribute("data-robovac") === "refit").length === 1, { code, text: sheet().textContent });
    RC.closeRobovacCard();
  }
  // Anywhere but the Mapping tab: that page, through Home Assistant's router; the card closes. Inside PadSpan's own
  // panel (the Atlas as Overview, or Mapping's Atlas builder) Home Assistant only changes the route, so the panel's
  // location-changed handler (panel.js _urlLinks and _robotRefitLink, lifted and run here) is what opens the block.
  const pushed = [], replaced = [], opened = [];
  const loc = { origin: "http://ha.local", pathname: "/padspan-ha", search: "", hash: "",
    get href() { return this.origin + this.pathname + this.search + this.hash; } };
  const goUrl = (p) => { const u = new URL(p, loc.origin); loc.pathname = u.pathname; loc.search = u.search; loc.hash = u.hash; };
  globalThis.location = loc;
  globalThis.history = { state: null, pushState(s, _t, p) { this.state = s; pushed.push(p); goUrl(p); },
    replaceState(s, _t, p) { this.state = s; if (p) { replaced.push(p); goUrl(p); } } };
  const PANEL = readFileSync(join(WWW, "panel.js"), "utf-8").replace(/\r\n/g, "\n");
  const lift = (head) => { const i = PANEL.indexOf(`  ${head}{`); return i < 0 ? "" : PANEL.slice(i + head.length + 3, PANEL.indexOf("\n  }\n", i)); };
  const panel = { state: { view: "overview", mapsTab: "lights" },
    _openLinkedView(id) { this.state.view = id; opened.push(id); }, _openUrlTargets() {}, _tracebackWindow() { return false; } };
  panel._robotRefitLink = new Function("q", lift("_robotRefitLink(q)"));
  panel._robotBuildLink = new Function("q", lift("_robotBuildLink(q)"));
  panel._linkRead = new Function(lift("_linkRead()"));
  panel._urlLinks = new Function("_VIEW_PATHS", lift("_urlLinks()")).bind(panel, {});
  globalThis.dispatchEvent = (e) => { if (e && e.type === "location-changed") panel._urlLinks(); return true; };
  for (const round of [1, 2]) {
    panel.state.view = "overview";
    if (panel.state._vacuumImport) panel.state._vacuumImport.refit = false;   // the block read it (robovac_link.js refitPart)
    await open({ ...READY, map_check: "map_changed" });
    await press1(link("Re-fit its map to its floor"));
    const v = panel.state._vacuumImport || {};
    // The second tap is a new link too: robot= left the address once read.
    check("refit", pushed[round - 1] === "/padspan-ha?view=maps&tab=rooms&robot=refit" && !sheet()
      && panel.state.view === "maps" && panel.state.mapsTab === "rooms" && v.open === true && v.refit === true && opened.length === round
      && loc.search === "?view=maps&tab=rooms" && panel._linkRead() && replaced[round - 1] === "/padspan-ha?view=maps&tab=rooms",
      { round, pushed: [...pushed], replaced: [...replaced], opened: [...opened], search: loc.search, state: { ...panel.state } });
  }
  delete globalThis.dispatchEvent; delete globalThis.location;
  // From the Mapping tab: the host opens the block with the re-fit asked for, no page load.
  const asked = [];
  await open({ ...READY, map_check: "map_changed" }, true, [], false, null, { openImport: (o) => { asked.push(o); } });
  pushed.length = 0;
  await press1(link("Re-fit its map to its floor"));
  check("refit", asked.length === 1 && asked[0] && asked[0].refit === true && pushed.length === 0 && !sheet(), { asked, pushed });
  // Its map where it was, no dock on it, or a wall: no re-fit.
  for (const [st, kiosk] of [[{ ...READY, map_check: null }, false], [{ ...READY, map_check: "no_dock" }, false], [{ ...READY, map_check: "map_changed" }, true]]) {
    await open(st, true, [], kiosk);
    check("refit", !link("Re-fit its map"), { map_check: st.map_check, kiosk, text: sheet().textContent });
    RC.closeRobovacCard();
  }
  // The refusal's own words say where it is fixed now, and that the rooms stay.
  await open({ ...READY, map_check: "map_changed" });
  check("refit", sheet().textContent.includes("Importing its map again fixes it: Mapping → Layout → Import from a robovac, on the floor it cleans; your rooms stay.")
    && !sheet().textContent.includes("onto a floor with no plan or rooms yet"), sheet().textContent);
  RC.closeRobovacCard();
  const lang = await I.useLanguage({ language: "de" }, ["aboard2", "robot"]);
  await open({ ...READY, map_check: "map_changed" });
  const de = sheet().textContent;
  check("refit", lang === "de" && de.includes("Seine Karte neu an seine Etage anpassen: Karten → Aufteilung → Import from a robovac")
    && de.includes("auf der Etage, die er reinigt; deine Räume bleiben.") && !de.includes("Re-fit"), de);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["aboard2", "robot"]);
}

// ── The Beacon improvement program (2026-11-27; robovac_beacon.js, contracts §21.9.1) ──
// The card's three hooks: the reading's headline before Paused with its line and Skip, the stuck line and Resume, the
// block above Room location, and on a wall the line alone. The program's own cases are tests/js/robovac_beacon.mjs.
{
  const BK = (name) => FIX(`beacon/${name}`);
  const D = FIX("status_dreame");
  const paused = { ...D.state, status: "paused" };
  const { hass } = await open({ ...D, state: paused, beacon: BK("beacon_reading") });
  const text = sheet().textContent;
  check("beacon-line", text.includes("Pausing for a beacon reading (2 of 3) · battery 96 %") && !text.includes("Paused · battery")
    && text.includes("45 s left · Kitchen") && btn("Skip this reading"), text);
  check("beacon-line", text.indexOf("Pausing for a beacon reading") < text.indexOf("45 s left") && text.indexOf("45 s left") < text.indexOf("Through Home Assistant"), text);
  await press(btn("Skip this reading"));
  const c = hass.sent.filter(m => m.type === "padspan_ha/robot_vacuum_clean");
  check("beacon-line", c.length === 1 && c[0].action === "beacon_skip", hass.sent);
  RC.closeRobovacCard();
  // With §17's derived status in the answer, its renderer draws the reading: the card's own hooks stand aside.
  await open({ ...D, state: paused, beacon: BK("beacon_reading"), derived: { state: "beacon_reading" } });
  check("beacon-line", !sheet().textContent.includes("Pausing for a beacon reading") && !btn("Skip this reading"), sheet().textContent);
  RC.closeRobovacCard();
  await open({ ...D, state: paused, beacon: BK("beacon_stuck") });
  const st = sheet().textContent;
  check("beacon-stuck", st.includes("Paused · battery 96 %") && st.includes("The beacon reading ended but the robovac did not resume: tap Resume.") && btn("Resume"), st);
  RC.closeRobovacCard();
  await open({ ...D, beacon: BK("beacon_docked") });
  const pt = sheet().textContent;
  check("beacon-part", pt.includes("Beacon improvement program") && btn("Bypass beacon improvement program")
    && pt.indexOf("Beacon improvement program") < pt.indexOf("The robovac drives to spots") && pt.indexOf("What works with this robovac") < pt.indexOf("Beacon improvement program"), pt);
  RC.closeRobovacCard();
  // A status without "beacon" (a backend before the program): the card as before.
  await open(D);
  check("beacon-part", !sheet().textContent.includes("Beacon improvement program") && !sheet().textContent.includes("beacon reading"), sheet().textContent);
  RC.closeRobovacCard();
  const { hass: hw } = await open({ ...D, state: paused, beacon: BK("beacon_reading") }, true, [], true);
  const wt = sheet().textContent;
  check("beacon-wall", wt.includes("Pausing for a beacon reading (2 of 3)") && wt.includes("45 s left · Kitchen") && !btn("Skip this reading")
    && !wt.includes("Beacon improvement program") && !hw.sent.some(m => m.type !== "padspan_ha/vacuum_robot_status" && m.type !== "padspan_ha/robot_vacuum_atlas"), wt);
  RC.closeRobovacCard();
}

// The full card, in the order of use (the owner, 2026-11-30: "open up the complete card ... More like the emergency
// lights button and card"): the robot's state and buttons, its presets to start, its map, all its own settings open,
// then Setup and results. Its presets come from the Atlas card's answer and start through it; Full house asked first
// (2026-12-04: "Keep it on Full house only"), a group at once, rooms picked and then Go.
{
  ATLAS_ANSWER = { shown: true, state: { status: "docked" }, presets: [{ id: "full" }, { id: "p_1", name: "Kitchen + hall", rooms: 2 }],
    can: { start: true, rooms: true, pause: false, home: false } };
  const withSettings = (kiosk, ask) => {
    const hass = fakeHass({ ...READY, link: { ...READY.link, vacuum_entity: "vacuum.robot" } });
    hass.entities = { "vacuum.robot": { device_id: "d1" }, "switch.robot_carpet_boost": { device_id: "d1" } };
    hass.devices = { d1: { name: "Robot" } };
    hass.states = { "vacuum.robot": { state: "docked", attributes: { friendly_name: "Robot" } },
      "switch.robot_carpet_boost": { state: "on", attributes: { friendly_name: "Robot Carpet boost" } } };
    RC.openRobovacCard({ hass, kiosk, toast: () => {}, ask }, { lines: ["Where its own map says it is", "Hold it for its card"] });
    return hass;
  };
  const asks = [];
  const hass = withSettings(false, async (q, yes) => { asks.push([q, yes]); return asks.length > 1; });
  const cleans = () => hass.sent.filter(m => m.type === "padspan_ha/robot_vacuum_clean");
  await tick(); await tick();
  const text = sheet().textContent, at = (x) => text.indexOf(x);
  check("full-order", at("Docked") > 0 && at("Docked") < at("Clean") && at("Clean") < at("The robovac's map")
    && at("The robovac's map") < at("The robovac's own settings (1)") && at("The robovac's own settings (1)") < at("Cleaning settings · 1")
    && at("Cleaning settings · 1") < at("Setup and results") && at("Setup and results") < at("Room location"), text);
  // Its settings open without a tap; not the small card's "hold it" hint, but its other lines.
  check("full-order", !text.includes("Hold it for its card") && text.includes("Where its own map says it is")
    && text.includes("▾ The robovac's own settings (1)"), text);
  check("full-order", !!btn("Full house") && !!btn("Kitchen + hall") && !btn("Full house").disabled && !btn("Kitchen + hall").disabled,
    all(sheet(), "button").map(b => b.textContent));
  // Full house: asked first in the host's box; No sends nothing, Yes starts it with the screen's confirm.
  await press(btn("Full house"));
  check("presets-start", asks.length === 1 && asks[0][0] === "Start cleaning the whole house?" && asks[0][1] === "Start"
    && cleans().length === 0, [asks, hass.sent]);
  await press(btn("Full house"));
  check("presets-start", asks.length === 2 && cleans().length === 1 && cleans()[0].action === "preset"
    && cleans()[0].preset_id === "full" && cleans()[0].confirm === true, [asks, cleans()]);
  // A group: at once, asking nothing, with the screen's confirm (its press).
  await press(btn("Kitchen + hall"));
  check("presets-start", asks.length === 2 && cleans().length === 2 && cleans()[1].preset_id === "p_1" && cleans()[1].confirm === true, [asks, cleans()]);
  RC.closeRobovacCard();
  // Rooms: a tap picks (✓) or lets go; Go after them starts the rooms picked together, in the order picked, at once;
  // the pick cleared once started; closing the card clears it too.
  ATLAS_ANSWER = { shown: true, state: { status: "docked" }, presets: [{ id: "full" },
    { id: "room:s::1:Den:Den", name: "Den", rooms: 1, room: true }, { id: "room:s::2:Hall:Hall", name: "Hall", rooms: 1, room: true },
    { id: "p_1", name: "Kitchen + hall", rooms: 2 }], can: { start: true, rooms: true, pause: false, home: false } };
  const rasks = [];
  const rh = withSettings(false, async (q, yes) => { rasks.push([q, yes]); return true; });
  await tick(); await tick();
  const rcleans = () => rh.sent.filter(m => m.type === "padspan_ha/robot_vacuum_clean");
  const order = () => all(sheet(), "button").map(b => b.getAttribute("data-preset-start")).filter(Boolean);
  check("presets-start", JSON.stringify(order()) === JSON.stringify(["full", "room:s::1:Den:Den", "room:s::2:Hall:Hall", "p_1"]), order());
  await press(btn("Hall")); await press(btn("Den"));
  check("presets-start", !!btn("✓ Hall") && btn("✓ Hall").getAttribute("aria-pressed") === "true" && !!btn("Go · 2 rooms")
    && JSON.stringify(order()) === JSON.stringify(["full", "room:s::1:Den:Den", "room:s::2:Hall:Hall", "go", "p_1"]) && rcleans().length === 0, order());
  await press(btn("✓ Den"));
  check("presets-start", !!btn("Den") && !!btn("Go · 1 room"), order());
  await press(btn("Den"));
  await press(btn("Go · 2 rooms"));
  check("presets-start", rasks.length === 0 && rcleans().length === 1 && rcleans()[0].preset_id === "rooms" && rcleans()[0].confirm === true
    && JSON.stringify(rcleans()[0].room_ids) === JSON.stringify(["room:s::2:Hall:Hall", "room:s::1:Den:Den"]) && !btn("✓ Hall") && !btn("Go · 1 room"),
    [rasks, rcleans(), order()]);
  await press(btn("Hall"));
  RC.closeRobovacCard();
  withSettings(false, async () => true);
  await tick(); await tick();
  check("presets-start", !!btn("Hall") && !btn("✓ Hall") && !order().includes("go"), order());
  RC.closeRobovacCard();
  // Full house: an accent outline, never filled, so it never looks picked (review 2026-12-04); a picked room is filled.
  withSettings(false, async () => true);
  await tick(); await tick();
  await press(btn("Den"));
  check("presets-start", btn("Full house").style.getPropertyValue("border") === "2px solid #52b788"
    && btn("Full house").style.getPropertyValue("background") !== "#2d6a4f" && btn("✓ Den").style.getPropertyValue("background") === "#2d6a4f",
    [btn("Full house").style.cssText, btn("✓ Den").style.cssText]);
  RC.closeRobovacCard();
  // A start on its way: every start button greyed, so a draw meanwhile (a room tapped) never brings back a live Go or
  // group, and a second tap sends nothing more (review 2026-12-04).
  const dh = withSettings(false, async () => true);
  await tick(); await tick();
  let release = null;
  const gate = new Promise((r) => { release = r; });
  const plainWS = dh.callWS;
  dh.callWS = async (msg) => {
    if (msg.type !== "padspan_ha/robot_vacuum_clean") return plainWS(msg);
    dh.sent.push(msg); await gate; return { ok: true, ...ATLAS_ANSWER };
  };
  const dcleans = () => dh.sent.filter(m => m.type === "padspan_ha/robot_vacuum_clean");
  const goNow = () => all(sheet(), "button").find(b => b.getAttribute("data-preset-start") === "go");
  await press(btn("Hall"));
  const first = press(goNow());
  await tick(); await tick();
  await press(btn("Den"));
  // Not awaited: a second start would wait on the gate too.
  const again = [press(goNow()), press(btn("Kitchen + hall"))];
  await tick(); await tick();
  check("presets-start", dcleans().length === 1 && goNow() && goNow().disabled && btn("Kitchen + hall").disabled && !btn("✓ Den"),
    [dcleans(), order()]);
  release(); await first; await Promise.all(again); await tick(); await tick();
  check("presets-start", dcleans().length === 1 && !goNow() && !btn("Kitchen + hall").disabled && !btn("Hall").disabled, order());
  RC.closeRobovacCard();
  ATLAS_ANSWER = { shown: true, state: { status: "docked" }, presets: [{ id: "full" }, { id: "p_1", name: "Kitchen + hall", rooms: 2 }],
    can: { start: true, rooms: true, pause: false, home: false } };
  // While the robot cannot start one: there, greyed.
  ATLAS_ANSWER = { ...ATLAS_ANSWER, can: { start: false, rooms: false } };
  await open(READY);
  check("presets-start", !!btn("Full house") && btn("Full house").disabled && btn("Kitchen + hall").disabled, sheet().textContent);
  RC.closeRobovacCard();
  // A refusal in the Atlas card's own words.
  ATLAS_ANSWER = { ...ATLAS_ANSWER, can: { start: true, rooms: true } };
  const r = await open(READY, true, [], false, (m) => (m.type === "padspan_ha/robot_vacuum_clean" ? Object.assign(new Error("x"), { code: "not_charging" }) : null),
    { ask: async () => true });
  await press(btn("Full house"));
  check("presets-start", r.toasts.some(([m, bad]) => bad && m.startsWith("A clean starts only with the robovac charging on its dock")), r.toasts);
  RC.closeRobovacCard();
  // The first group through Home Assistant's own room cleaning on a kind of robot (2026-12-01): refused
  // areas_untested, asked once more in the host's box, and sent again with the OK; No sends nothing more.
  for (const yes of [true, false]) {
    const okAsks = [];
    const r2 = await open(READY, true, [], false,
      (m) => (m.type === "padspan_ha/robot_vacuum_clean" && !m.ok_areas ? Object.assign(new Error("x"), { code: "areas_untested" }) : null),
      { ask: async (q) => { okAsks.push(q); return yes; } });
    await press(btn("Kitchen + hall"));
    const sent2 = r2.hass.sent.filter(m => m.type === "padspan_ha/robot_vacuum_clean");
    check("presets-areas", okAsks.length === 1 && sent2.length === (yes ? 2 : 1) && (!yes || sent2[1].ok_areas === true)
      && r2.toasts.some(([m, bad]) => !bad && m === "Started: Kitchen + hall") === yes && !r2.toasts.some(([, bad]) => bad),
      [yes, okAsks, sent2, r2.toasts]);
    RC.closeRobovacCard();
  }
  // No presets the robot can start from here: no Clean section.
  ATLAS_ANSWER = { shown: true, presets: [], can: {} };
  await open(READY);
  check("presets-start", !sheet().textContent.includes("Clean") || !btn("Full house"), sheet().textContent);
  RC.closeRobovacCard();
  // On a wall: its presets and its settings too; nothing of Setup and results.
  ATLAS_ANSWER = { shown: true, presets: [{ id: "full" }], can: { start: true } };
  const wallAsks = [];
  const wh = withSettings(true, async (q, yes) => { wallAsks.push([q, yes]); return false; });
  await tick(); await tick();
  const wt = sheet().textContent;
  // Its settings by group (2026-12-01), the group's button there on a wall too.
  check("wall-full", !!btn("Full house") && wt.includes("Cleaning settings · 1") && btn("Dock") && !wt.includes("Setup and results")
    && !wt.includes("Room location") && !sheet().style.zoom, wt);
  // Start on a wall asks first, in the host's box (review 2026-11-30); No sends nothing.
  await press(btn("Start"));
  check("wall-full", wallAsks.length === 1 && wallAsks[0][0] === "Start the robovac?" && wallAsks[0][1] === "Start"
    && !wh.sent.some(m => m.type === "padspan_ha/vacuum_robot_control"), [wallAsks, wh.sent]);
  RC.closeRobovacCard();
  ATLAS_ANSWER = null;
}

console.log(JSON.stringify({ cases, failures }));
