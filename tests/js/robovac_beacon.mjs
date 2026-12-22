// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Beacon improvement program on the robovac card (views/robovac_beacon.js
// and views/robovac_beacon_line.js), RUN through the real card
// (views/robovac_card.js) against a fake Home Assistant connection and the
// contract's hand-off fixtures (tests/fixtures/robot/beacon/, contracts
// §21.11.2): the switch, the outside switch, Bypass and Turn back on, the
// reading's line with Skip, a reading the robot did not resume from with
// Resume, the program turned off by itself, the last clean, the held question,
// the scoreboard and its results map, the download, a wall, someone who is not
// an administrator, German, and every closed code in words. And the Atlas's
// line (atlasBeacon) and the §17 words (derivedWords).
//
// usage: robovac_beacon.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_beacon.mjs <www/padspan-ha dir>"); process.exit(2); }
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
// The clock the block's "at most once a minute" reads.
let NOW = Date.UTC(2026, 10, 28, 18, 0, 0);
Date.now = () => NOW;

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const RC = await import(pathToFileURL(join(WWW, "views", "robovac_card.js")).href);
const B = await import(pathToFileURL(join(WWW, "views", "robovac_beacon.js")).href);
const L = await import(pathToFileURL(join(WWW, "views", "robovac_beacon_line.js")).href);
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const BK = (name) => FIX(`beacon/${name}`);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const sheet = () => all(document.body, "div").find(d => d.className === "ps-robovac-card");
const btn = (label) => all(sheet(), "button").find(b => b.textContent === label);
const byKey = (key) => all(sheet(), "button").find(b => b.attributes && b.attributes["data-robovac"] === key)
  || all(sheet(), "div").find(b => b.attributes && b.attributes["data-robovac"] === key);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await tick(); await tick(); };

const D = FIX("status_dreame");
const status = (beacon, more = {}) => ({ ...D, beacon, ...more });
const paused = { ...D.state, status: "paused" };

/** A fake connection: answers[type] is a value or a function of the message; every message is kept. */
function fakeHass(answers, admin = true) {
  const sent = [];
  return {
    sent,
    user: { is_admin: admin },
    callWS: async (msg) => {
      sent.push(msg);
      const a = answers[msg.type.replace("padspan_ha/", "")];
      const v = typeof a === "function" ? a(msg) : a;
      return v === undefined ? { ok: true } : v;
    },
  };
}
async function open(st, { admin = true, kiosk = false, answers = {} } = {}) {
  RC.closeRobovacCard();
  const hass = fakeHass({ vacuum_robot_status: () => (typeof st === "function" ? st() : st), robot_beacon_results: BK("beacon_results"), ...answers }, admin);
  const toasts = [];
  RC.openRobovacCard({ hass, kiosk, toast: (m, bad) => toasts.push([m, !!bad]) }, { lines: [] });
  for (let i = 0; i < 4; i++) await tick();
  return { hass, toasts };
}
const types = (h) => h.sent.map(m => m.type.replace("padspan_ha/", ""));
const sentOf = (h, type) => h.sent.filter(m => m.type === `padspan_ha/${type}`);
const text = () => sheet().textContent;

// Off: the switch off, its line; nothing else of the program, nothing read for it. Pressed: {on: true}.
{
  const { hass } = await open(status(BK("beacon_off")));
  const sw = byKey("beacon-on");
  check("off", sw && sw.attributes.role === "switch" && sw.attributes["aria-checked"] === "false" && sw.textContent === "Off", sw && sw.attributes);
  check("off", text().includes("Beacon improvement program") && text().includes("Pauses the robovac at a new spot on each clean to check where PadSpan places its tag. Adds at most 30 % to a clean.")
    && text().includes("Nothing goes into calibration: Calibration from the robovac, below, is Off or not chosen yet."), text());
  check("off", !btn("Bypass beacon improvement program") && !byKey("beacon-outside") && !text().includes("The robovac's tag at rest")
    && !text().includes("Download the readings"), text());
  check("off", !types(hass).includes("robot_beacon_results"), types(hass));
  await press(sw);
  const set = sentOf(hass, "robot_beacon_set");
  check("off", set.length === 1 && set[0].on === true && Object.keys(set[0]).join() === "type,on", set);
}

// On, docked: the last clean, nothing asked about the tag (2026-12-15), Bypass offered, the outside switch off.
{
  await open(status(BK("beacon_docked")));
  const tx = text();
  check("on-docked", byKey("beacon-on").attributes["aria-checked"] === "true" && byKey("beacon-on").textContent === "On", byKey("beacon-on").attributes);
  check("on-docked", tx.includes("Last clean: 3 beacon readings, +4 min 51 s (16 % of the clean)"), tx);
  check("on-docked", !/still on the robovac|wait for your answer/.test(tx), tx);
  check("on-docked", tx.includes("Only cleans PadSpan starts get pauses: Full house and the presets on an Atlas screen, and Start on this card.")
    && tx.includes("Sweeping only: a clean that mops makes no pauses.") && byKey("beacon-outside").attributes["aria-checked"] === "false", tx);
  check("on-docked", btn("Bypass beacon improvement program") && tx.includes("The next clean makes no beacon readings; after it the program carries on by itself."), tx);
  // The mop setting is not drawn in this beta (contracts §21.3.1, §21.13 item 9).
  check("on-docked", !/mop jobs|pause in mop|Pause during mopping/i.test(tx), tx);
}

// A reading going: its headline before Paused, the time left and the room, and Skip this reading.
{
  const { hass, toasts } = await open(status(BK("beacon_reading"), { state: paused }));
  const tx = text();
  check("reading", tx.includes("Pausing for a beacon reading (2 of 3) · battery 96 %") && !tx.includes("Paused ·"), tx);
  check("reading", byKey("beacon-reading") && byKey("beacon-reading").textContent.startsWith("45 s left · Kitchen"), byKey("beacon-reading") && byKey("beacon-reading").textContent);
  check("reading", tx.includes("This clean so far: 2 beacon readings, +2 min 30 s (14 %)"), tx);
  // The line sits right under the state, above the robot's own buttons.
  check("reading", tx.indexOf("45 s left") < tx.indexOf("Start") || !btn("Start"), tx);
  await press(btn("Skip this reading"));
  const c = sentOf(hass, "robot_vacuum_clean");
  check("reading", c.length === 1 && c[0].action === "beacon_skip" && Object.keys(c[0]).join() === "type,action", c);
  check("reading", toasts.some(([m, bad]) => !bad && m === "Skipped: the robovac carries on cleaning"), toasts);
  // With an outing open, Bypass says it is this clean's.
  await press(btn("Bypass beacon improvement program"));
  check("reading", sentOf(hass, "robot_vacuum_clean").slice(-1)[0].action === "beacon_bypass"
    && toasts.some(([m]) => m === "Bypassed: this clean makes no more beacon readings"), toasts);
}

// A reading the robot did not resume from, and one found after a restart: their words and Resume.
{
  const { hass, toasts } = await open(status(BK("beacon_stuck"), { state: paused }));
  const tx = text();
  check("stuck", tx.includes("Paused · battery 96 %") && tx.includes("The beacon reading ended but the robovac did not resume: tap Resume."), tx);
  check("stuck", tx.includes("The robovac did not carry on after a reading, so no more were made."), tx);
  await press(btn("Resume"));
  const c = sentOf(hass, "robot_vacuum_clean");
  check("stuck", c.length === 1 && c[0].action === "beacon_skip", c);
  check("stuck", toasts.some(([m]) => m === "Resuming the robovac"), toasts);
}
{
  const { hass } = await open(status(BK("beacon_restart"), { state: paused }));
  check("restart", text().includes("Paused for a beacon reading before Home Assistant restarted: resume it?")
    && text().includes("Last clean: 1 beacon reading, +1 min 35 s (9 % of the clean)"), text());
  await press(btn("Resume"));
  check("restart", sentOf(hass, "robot_vacuum_clean").map(m => m.action).join() === "beacon_skip", hass.sent);
}

// Turned off by itself: why, said; the switch turns it back on; what it recorded still shown.
{
  const { hass } = await open(status(BK("beacon_auto_off")));
  const tx = text();
  check("auto-off", tx.includes("Turned off: after its first beacon reading the robovac did not carry on with the same clean. Turn it on to try once more."), tx);
  check("auto-off", tx.includes("Last clean: 1 beacon reading, +1 min 44 s (12 % of the clean)")
    && tx.includes("The robovac did not carry on after a reading, so no more were made.") && !btn("Bypass beacon improvement program"), tx);
  await press(byKey("beacon-on"));
  const set = sentOf(hass, "robot_beacon_set");
  check("auto-off", set.length === 1 && set[0].on === true && Object.keys(set[0]).join() === "type,on", set);
}

// Bypassed for the next clean: its line and Turn back on; no Bypass button.
{
  const { hass, toasts } = await open(status(BK("beacon_bypassed")));
  check("bypassed", text().includes("Beacon readings bypassed for the next clean") && !btn("Bypass beacon improvement program"), text());
  await press(btn("Turn back on"));
  check("bypassed", sentOf(hass, "robot_vacuum_clean").map(m => m.action).join() === "beacon_unbypass"
    && toasts.some(([m]) => m === "Beacon readings are on again"), { sent: hass.sent, toasts });
  const B2 = BK("beacon_bypassed");
  await open(status({ ...B2, bypass: { on: true, next: false } }));
  check("bypassed", text().includes("Beacon readings bypassed for this clean"), text());
}

// Bypass, docked: the next clean, said so.
{
  const { hass, toasts } = await open(status(BK("beacon_docked")));
  await press(btn("Bypass beacon improvement program"));
  const c = sentOf(hass, "robot_vacuum_clean");
  check("bypass", c.length === 1 && c[0].action === "beacon_bypass" && Object.keys(c[0]).join() === "type,action", c);
  check("bypass", toasts.some(([m, bad]) => !bad && m === "Bypassed: the next clean makes no beacon readings"), toasts);
}

// A robot PadSpan can't pause and resume: why, and no Bypass.
{
  await open(status(BK("beacon_no_pause")));
  check("no-pause", text().includes("PadSpan can't pause this robovac and have it carry on with the same clean, so it makes no pauses. It still records where the robovac cleaned and where it stood still.")
    && !btn("Bypass beacon improvement program"), text());
}

// Also pause cleans started outside PadSpan: off by default, its caution line, each press its own value.
{
  const { hass } = await open(status(BK("beacon_docked")));
  check("outside-switch", text().includes("Also pause cleans started outside PadSpan")
    && text().includes("Someone who started a clean in the robovac's own app may not expect it to stop for a minute and a half."), text());
  await press(byKey("beacon-outside"));
  const set = sentOf(hass, "robot_beacon_set");
  check("outside-switch", set.length === 1 && set[0].outside === true && Object.keys(set[0]).join() === "type,outside", set);
  const { hass: h2 } = await open(status({ ...BK("beacon_docked"), outside: true }));
  check("outside-switch", byKey("beacon-outside").attributes["aria-checked"] === "true", byKey("beacon-outside").attributes);
  await press(byKey("beacon-outside"));
  check("outside-switch", sentOf(h2, "robot_beacon_set")[0].outside === false, h2.sent);
}

// Also read small rooms as it cleans (no stop): off by default, its line, each press its own value; none while off.
{
  const { hass } = await open(status(BK("beacon_docked")));
  check("small-rooms-switch", text().includes("Also read small rooms as it cleans (no stop)")
    && text().includes("A room of 6 m² or less, like a pantry: the robovac's whole time inside is one reading, also while it mops. While this is on, such rooms have no survey spots.")
    && byKey("beacon-small-rooms").attributes.role === "switch" && byKey("beacon-small-rooms").attributes["aria-checked"] === "false", text());
  await press(byKey("beacon-small-rooms"));
  const set = sentOf(hass, "robot_beacon_set");
  check("small-rooms-switch", set.length === 1 && set[0].small_rooms === true && Object.keys(set[0]).join() === "type,small_rooms", set);
  const { hass: h2 } = await open(status({ ...BK("beacon_docked"), small_rooms: true }));
  check("small-rooms-switch", byKey("beacon-small-rooms").attributes["aria-checked"] === "true", byKey("beacon-small-rooms").attributes);
  await press(byKey("beacon-small-rooms"));
  check("small-rooms-switch", sentOf(h2, "robot_beacon_set")[0].small_rooms === false, h2.sent);
  await open(status(BK("beacon_off")));
  check("small-rooms-switch", !byKey("beacon-small-rooms"), text());
}

// The scoreboard: coverage, right floor and right room with their intervals, the error, per room, too few, the tag line.
{
  const RS = { ...D.room_score, on: true, rooms: [{ room: "Kitchen", pc: 94, n: 312 }, { room: "Hall", pc: 70, n: 88 }] };
  const { hass } = await open(status(BK("beacon_docked"), { room_score: RS }));
  const tx = text();
  check("scoreboard", sentOf(hass, "robot_beacon_results").length === 1 && Object.keys(sentOf(hass, "robot_beacon_results")[0]).join() === "type", hass.sent);
  check("scoreboard", tx.includes("The robovac's tag at rest") && tx.includes("Survey spots visited: 7 of 8")
    && tx.includes("Right floor: 5 of 6 spots (44–97 %)") && tx.includes("Right room: 4 of 6 spots (30–90 %)")
    && tx.includes("Typical error 1.2 m; 3 in 4 within 2.1 m"), tx);
  check("scoreboard", tx.includes("Kitchen: right room 3 of 3 (44–100 %)") && tx.includes("Hall: right room 1 of 3 (6–79 %)")
    && tx.includes("Too few spots yet: Office"), tx);
  check("scoreboard", tx.includes("These scores are for the tag riding on the robovac, about 10 cm off the floor and standing still, not for a phone someone carries."), tx);
  check("scoreboard", tx.includes("While it cleans: 89 % right room"), tx);
  // The block sits above Room location, below the robot's own state.
  check("scoreboard", tx.indexOf("Beacon improvement program") < tx.indexOf("The robovac drives to spots") && tx.indexOf("Docked") < tx.indexOf("Beacon improvement program"), tx);
  // Without WP13's rooms, no moving score.
  await open(status(BK("beacon_docked")));
  check("scoreboard", !text().includes("While it cleans:") && text().includes("These scores are for the tag riding on the robovac"), text());
}
{
  await open(status(BK("beacon_docked")), { answers: { robot_beacon_results: BK("beacon_results_empty") } });
  const tx = text();
  // No survey spot planned yet (2026-11-29, seen on a real house just turned on): no "0 of 0", the next line says when.
  check("scoreboard-empty", !tx.includes("Survey spots visited") && tx.includes("No survey spot scored yet: the first ones come with the next cleans.")
    && !tx.includes("Right floor:") && !btn("Show the results map") && tx.includes("These scores are for the tag riding on the robovac"), tx);
  // Before the answer is in: said so, once.
  RC.closeRobovacCard();
  const hass = fakeHass({ vacuum_robot_status: status(BK("beacon_docked")), robot_beacon_results: () => new Promise(() => {}) });
  RC.openRobovacCard({ hass, toast() {} }, { lines: [] });
  for (let i = 0; i < 4; i++) await tick();
  check("scoreboard-empty", text().includes("Reading the results…") && sentOf(hass, "robot_beacon_results").length === 1, text());
}

// The results map: drawn only when asked, one dot per survey spot coloured by its result and sized by its error, the
// room outlines, the dock and the legend; an SVG made as a string; nothing read for it.
{
  const { hass } = await open(status(BK("beacon_docked")));
  const before = hass.sent.length;
  check("results-map", btn("Show the results map") && !byKey("beacon-map").innerHTML, byKey("beacon-map") && byKey("beacon-map").innerHTML);
  await press(btn("Show the results map"));
  const box = byKey("beacon-map");
  const svg = all(box, "div").map(d => d.innerHTML || "").find(h => h.startsWith("<svg")) || "";
  const circles = svg.match(/<circle [^>]*>/g) || [];
  const fills = (c) => circles.filter(x => x.includes(`fill="${c}"`)).length;
  check("results-map", circles.length === 8 && fills("#52b788") === 4 && fills("#fbbf24") === 1 && fills("#f87171") === 1 && fills("#64748b") === 2, circles);
  const r = (id) => { const c = circles.find(x => x.includes(`cx="${id[0]}" cy="${id[1]}"`)); return c && c.match(/ r="([\d.]+)"/)[1]; };
  check("results-map", r([1.25, 1.25]) === "0.17" && r([6.25, 2.25]) === "0.36" && r([1.75, 4.25]) === "0.12" && r([3.25, 4.75]) === "0.12",
    [r([1.25, 1.25]), r([6.25, 2.25]), r([1.75, 4.25]), r([3.25, 4.75])]);
  check("results-map", (svg.match(/<polygon /g) || []).length === 3 && svg.includes('class="beacon-dock"') && svg.includes(">Kitchen</text>")
    && svg.includes('aria-label="The results map"') && svg.endsWith("</svg>"), svg.slice(0, 400));
  check("results-map", box.textContent.includes("right room") && box.textContent.includes("wrong room, right floor") && box.textContent.includes("wrong floor")
    && box.textContent.includes("not visited yet") && box.textContent.includes("The bigger the dot, the bigger the error."), box.textContent);
  check("results-map", hass.sent.length === before && btn("Hide the results map"), hass.sent.slice(before));
  // A room's name is text in the SVG, never markup.
  const evil = B.mapSvg({ outlines: [{ room: "<img src=x onerror=1>", points_m: [[0, 0], [1, 0], [1, 1]] }], cells: [], dock_xy: null });
  check("results-map", !evil.includes("<img") && evil.includes("&lt;img"), evil);
  check("results-map", B.dotRadius(null) === 0.12 && B.dotRadius(0) === 0.12 && B.dotRadius(10) === 0.45 && Math.abs(B.dotRadius(1) - 0.2) < 1e-9, "radii");
  await press(btn("Hide the results map"));
  check("results-map", !(all(byKey("beacon-map"), "div").some(d => (d.innerHTML || "").startsWith("<svg"))) && btn("Show the results map"), "hidden again");
}

// The results are read again only when rev changes, and at most once a minute.
{
  let cur = BK("beacon_docked");
  const { hass } = await open(() => status(cur));
  const n = () => sentOf(hass, "robot_beacon_results").length;
  check("rev-reread", n() === 1, n());
  await flush(1); await tick();
  check("rev-reread", n() === 1 && sentOf(hass, "vacuum_robot_status").length >= 2, { n: n(), status: sentOf(hass, "vacuum_robot_status").length });
  cur = { ...cur, rev: 58 };
  NOW += 30000;
  await flush(1); await tick();
  check("rev-reread", n() === 1, "within the minute");
  NOW += 31000;
  await flush(1); await tick();
  check("rev-reread", n() === 2, n());
  NOW += 120000;
  await flush(1); await tick();
  check("rev-reread", n() === 2, "the same rev: not read again");
  RC.closeRobovacCard();
  await flush(2);
}

// Download the readings: two months, page by page until each one's end, one file made in the browser.
{
  const pages = {
    "|": { months: ["2026-10", "2026-11"], month: "2026-10", lines: ['{"a":1}', '{"a":2}'], offset: 0, total: 3, eof: false, manifest: { v: 1, rev: 57 } },
    "2026-10|2": { months: ["2026-10", "2026-11"], month: "2026-10", lines: ['{"a":3}'], offset: 2, total: 3, eof: true, manifest: null },
    "2026-11|0": { months: ["2026-10", "2026-11"], month: "2026-11", lines: ['{"b":1}', '{"b":2}'], offset: 0, total: 3, eof: false, manifest: null },
    "2026-11|2": { months: ["2026-10", "2026-11"], month: "2026-11", lines: ['{"b":3}'], offset: 2, total: 3, eof: true, manifest: null },
  };
  const blobs = [];
  const origURL = URL.createObjectURL;
  URL.createObjectURL = (b) => { blobs.push(b); return "blob:padspan/beacon"; };
  const made = [];
  const origCreate = document.createElement;
  document.createElement = (tag) => { const n = origCreate(tag); if (tag === "a") made.push(n); return n; };
  const { hass } = await open(status(BK("beacon_docked")), {
    answers: { robot_beacon_export: (m) => pages[m.month ? `${m.month}|${m.offset}` : "|"] },
  });
  check("download", text().includes("The readings stay on this Home Assistant: nothing is sent anywhere."), text());
  await press(btn("Download the readings"));
  await tick();
  const ex = sentOf(hass, "robot_beacon_export").map(m => `${m.month || ""}|${m.month ? m.offset : ""}`);
  check("download", ex.join(" ") === "| 2026-10|2 2026-11|0 2026-11|2", ex);
  const body = blobs.length === 1 ? await blobs[0].text() : "";
  check("download", body === '{"kind":"manifest","v":1,"rev":57}\n{"a":1}\n{"a":2}\n{"a":3}\n{"b":1}\n{"b":2}\n{"b":3}\n', body);
  const a = made.find(x => x.download);
  check("download", a && a.download === "padspan-beacon-readings.jsonl" && a.href === "blob:padspan/beacon", a && a.download);
  URL.createObjectURL = origURL;
  document.createElement = origCreate;
}

// A wall: the reading's line without a button, and no block.
{
  const { hass } = await open(status(BK("beacon_reading"), { state: paused }), { kiosk: true });
  const tx = text();
  // A wall has the robot's own buttons (its full card, 2026-11-30), never the program's.
  check("wall", tx.includes("Pausing for a beacon reading (2 of 3)") && tx.includes("45 s left · Kitchen") && !btn("Skip this reading")
    && !tx.includes("Beacon improvement program") && !tx.includes("The robovac's tag at rest")
    && all(sheet(), "button").map(b => b.textContent).join("|") === "✕|Start|Pause|Dock", tx);
  check("wall", !types(hass).includes("robot_beacon_results"), types(hass));
  await open(status(BK("beacon_stuck"), { state: paused }), { kiosk: true });
  check("wall", text().includes("The beacon reading ended but the robovac did not resume") && !btn("Resume"), text());
}

// Not an administrator: the card reads nothing, so nothing of the program either.
{
  const { hass } = await open(status(BK("beacon_reading"), { state: paused }), { admin: false });
  check("not-admin", hass.sent.length === 0 && !text().includes("beacon"), { sent: hass.sent, text: text() });
}

// The Atlas's robot card: the line and its buttons (atlasBeacon), and the §17 words.
{
  const r = L.atlasBeacon(FIX("beacon/atlas_beacon_reading").beacon);
  check("atlas-line", r && r.headline === "Beacon reading" && r.line === "45 s left · Kitchen" && r.first.length === 1 && r.last.length === 0
    && r.first[0].key === "beacon-skip" && r.first[0].primary === true && r.first[0].text === "Skip" && r.first[0].act.action === "beacon_skip"
    && r.first[0].ok === "Skipped: the robovac carries on cleaning", r);
  const s = L.atlasBeacon(FIX("beacon/atlas_beacon_stuck").beacon);
  check("atlas-line", s && s.headline === null && s.line === "The beacon reading ended but the robovac did not resume: tap Resume."
    && s.first[0].key === "beacon-resume" && s.first[0].text === "Resume" && s.first[0].act.action === "beacon_skip", s);
  const d = L.atlasBeacon(FIX("beacon/atlas_beacon_docked").beacon);
  check("atlas-line", d && !d.headline && !d.line && d.first.length === 0 && d.last.length === 1 && d.last[0].key === "beacon-bypass"
    && d.last[0].text === "Bypass beacon improvement program" && d.last[0].act.action === "beacon_bypass"
    && d.last[0].ok === "Bypassed: the next clean makes no beacon readings", d);
  const by = L.atlasBeacon({ ...FIX("beacon/atlas_beacon_docked").beacon, bypass: { on: true, next: false }, outing: true });
  check("atlas-line", by && by.line === "Beacon readings bypassed for this clean" && by.last[0].key === "beacon-unbypass"
    && by.last[0].act.action === "beacon_unbypass" && by.last[0].text === "Turn back on", by);
  const ro = L.atlasBeacon({ ...FIX("beacon/atlas_beacon_reading").beacon, reading: { ...FIX("beacon/atlas_beacon_reading").beacon.reading, room: "" } });
  check("atlas-line", ro.line === "45 s left", ro);
  // The program off (its second resume failure turns it off) with the robot still paused: the words and Resume stay.
  const so = L.atlasBeacon({ ...FIX("beacon/atlas_beacon_stuck").beacon, on: false });
  check("atlas-line", so && so.first[0].key === "beacon-resume" && so.line === s.line, so);
  check("atlas-line", L.atlasBeacon(null) === null && L.atlasBeacon({ on: false }) === null
    && L.atlasBeacon({ ...FIX("beacon/atlas_beacon_docked").beacon, can_bypass: false }) === null, "none");
  const w = L.derivedWords({ state: "beacon_reading", detail_args: { n: 2, of: 3, s: 45, room: "Kitchen" } });
  check("atlas-line", w && w.headline === "Pausing for a beacon reading (2 of 3)" && w.detail === "45 s left · Kitchen"
    && L.derivedWords({ state: "paused" }) === null, w);
  check("atlas-line", L.headline(BK("beacon_docked")) === null && L.headline(null) === null, "no reading, no headline");
}

// Every closed code has words, and each map holds exactly its list (beacon_codes.json).
{
  const codes = BK("beacon_codes");
  const same = (m, list) => JSON.stringify(Object.keys(m).sort()) === JSON.stringify([...list].sort());
  check("words", same(B.BEACON_WHY, codes.why) && same(B.BEACON_OFF, codes.off_why) && same(B.BEACON_QUIET, codes.quiet)
    && same(L.BEACON_STUCK, codes.stuck) && same(B.BEACON_REFUSED, codes.beacon_refused) && same(B.DOT, codes.results_cell),
  { why: Object.keys(B.BEACON_WHY), quiet: Object.keys(B.BEACON_QUIET) });
  for (const m of [B.BEACON_WHY, B.BEACON_OFF, B.BEACON_QUIET, L.BEACON_STUCK, B.BEACON_REFUSED]) {
    for (const [k, f] of Object.entries(m)) check("words", typeof f() === "string" && f().length > 10, k);
  }
  check("words", JSON.stringify(L.BEACON_ACTS) === '{"skip":"beacon_skip","bypass":"beacon_bypass","unbypass":"beacon_unbypass","tag_back":"beacon_tag_back"}', L.BEACON_ACTS);
  check("words", B.duration(291) === "4 min 51 s" && B.duration(45) === "45 s" && B.duration(60) === "1 min 0 s" && B.duration(null) === "0 s", B.duration(291));
  // Each quiet word drawn where a clean has it.
  for (const q of codes.quiet) {
    await open(status({ ...BK("beacon_docked"), last: { ...BK("beacon_docked").last, quiet: q } }));
    check("words", text().includes(B.BEACON_QUIET[q]()), q);
  }
  for (const w of codes.why) {
    await open(status({ ...BK("beacon_docked"), why: w }));
    check("words", text().includes(B.BEACON_WHY[w]()) && !btn("Bypass beacon improvement program"), w);
  }
}

// Readings that improve nothing are said at the top of the card: the slider never picked, or two cleans in a row with no
// point for a reason that counts; never for Off picked on purpose, spots already covered, or the program off.
{
  const C0 = (n, why, more) => ({ outing: "bo_" + JSON.stringify(why) + n, n, readings: 9, why, at: "2026-12-14T19:00:00+00:00", ...more });
  const on = (points, more) => ({ ...BK("beacon_docked"), on: true, tag_off: null, points, ...more });
  const said = (b) => B.pointsAlert(b);
  check("alert", said(on({ level: null, cleans: [] })).includes("pick Light, Medium or Heavy") && said(on({ level: "off", cleans: [] })) === "", "the slider");
  check("alert", said(on({ level: "heavy", cleans: [C0(0, { tag: 9 }), C0(0, { drift: 5, covered: 4 })] })) === "The last 2 cleans added no calibration points. Beacon improvement program, below, says why for each.", "two in a row");
  check("alert", [[C0(0, { tag: 9 })], [C0(0, { tag: 9 }), C0(4, { added: 4 })], [C0(0, { covered: 9 }), C0(0, { covered: 9 })]]
    .every(cleans => said(on({ level: "heavy", cleans })) === ""), "one, a good one between, or all covered");
  check("alert", said(on({ level: null, cleans: [] }, { on: false })) === "" && said(null) === "", "the program off");
  await open(status(on({ level: null, cleans: [] })));
  check("alert", !!byKey("points-alert") && text().indexOf("improve nothing yet") < text().indexOf("Setup and results"), text());
}

// The fell-off alarm (2026-12-11): at the top, flashing (steady where motion is reduced), with It's back on; the
// slider's line; each clean that added points, with its Undo behind a question.
{
  const alarm = { ...BK("beacon_docked"), tag_off: { since: "2026-12-11T20:00:00+00:00", how: "live", room: "Kitchen" },
    points: { level: "medium", cleans: [{ outing: "bo_1", n: 2, level: "medium", at: "2026-12-11T19:00:00+00:00", undone: false, removed: null },
      { outing: "bo_0", n: 1, level: "heavy", at: "2026-12-10T19:00:00+00:00", undone: true, removed: 1 }] } };
  const { hass } = await open(status(alarm), { answers: { robot_beacon_undo: { ok: true, removed: 2 } } });
  const al = byKey("beacon-tag-off");
  check("tag_off", al && al.className === "padspan-tag-off" && al.attributes.role === "alert" && text().includes("Beacon fell off on last run")
    && text().includes("Last seen moving near the Kitchen.") && all(al, "style").length === 1
    && all(al, "style")[0].textContent.includes("prefers-reduced-motion"), text());
  await press(byKey("beacon-tag-back"));
  check("tag_off", sentOf(hass, "robot_vacuum_clean").some(m => m.action === "beacon_tag_back"), hass.sent);
  check("points", text().includes("add new calibration points by Calibration from the robovac (Medium)") && text().includes(": 2 calibration points added (Medium)")
    && text().includes(": 1 point added, taken out again"), text());
  globalThis.confirm = () => true;
  await press(byKey("beacon-points-undo"));
  check("points", sentOf(hass, "robot_beacon_undo").length === 1 && sentOf(hass, "robot_beacon_undo")[0].outing === "bo_1", hass.sent);
  const { hass: h2 } = await open(status(alarm), { answers: { robot_beacon_undo: { ok: true, removed: 2 } } });
  globalThis.confirm = () => false;
  await press(byKey("beacon-points-undo"));
  check("points", sentOf(h2, "robot_beacon_undo").length === 0, "No asked: nothing sent");
  globalThis.confirm = () => true;
  // Points from earlier cleans (2026-12-15): a look when the server offers one, then each clean on its own press and question.
  check("earlier", !byKey("beacon-earlier-look"), "not offered unasked");
  const offer = { ...alarm, points: { ...alarm.points, again: true } };
  const cl = [{ outing: "bo_9", ended: "2026-12-04T18:00:00+00:00", n: 21, readings: 57, fell_off: true }, { outing: "bo_8", ended: "2026-12-03T18:00:00+00:00", n: 1, readings: 9, fell_off: false }];
  const { hass: h3 } = await open(status(offer), { answers: { robot_beacon_earlier: { ok: true, added: null, cleans: cl } } });
  await press(byKey("beacon-earlier-look"));
  check("earlier", sentOf(h3, "robot_beacon_earlier").length === 1 && !("outing" in sentOf(h3, "robot_beacon_earlier")[0]), h3.sent);
  check("earlier", text().includes(": 21 calibration points to add · PadSpan said its tag fell off") && text().includes(": 1 calibration point to add")
    && !byKey("beacon-earlier-look"), text());
  globalThis.confirm = () => false;
  await press(byKey("beacon-earlier-add"));
  check("earlier", sentOf(h3, "robot_beacon_earlier").length === 1, "No asked: nothing sent");
  globalThis.confirm = () => true;
  await press(byKey("beacon-earlier-add"));
  check("earlier", sentOf(h3, "robot_beacon_earlier").length === 2 && sentOf(h3, "robot_beacon_earlier")[1].outing === "bo_9", h3.sent);
  // Refused (it is no longer in the list): the list goes, and the look is offered again.
  await open(status(offer), { answers: { robot_beacon_earlier: (m) => {
    if (m.outing) throw Object.assign(new Error("gone"), { code: "not_found" });
    return { ok: true, added: null, cleans: cl };
  } } });
  await press(byKey("beacon-earlier-look"));
  await press(byKey("beacon-earlier-add"));
  check("earlier", !byKey("beacon-earlier-add") && !!byKey("beacon-earlier-look"), text());
  // None left: said once, and not offered again on this card.
  await open(status(offer), { answers: { robot_beacon_earlier: { ok: true, added: null, cleans: [] } } });
  await press(byKey("beacon-earlier-look"));
  check("earlier", !byKey("beacon-earlier-look") && !byKey("beacon-earlier-add"), text());
  // Past five, the cleans with points stay in reach of their Undo, folded away.
  const many = Array.from({ length: 8 }, (_, i) => ({ outing: "bo_m" + i, n: 1, readings: 3, why: {}, level: "heavy", at: "2026-12-01T00:00:00+00:00", undone: false }));
  await open(status({ ...alarm, points: { level: "heavy", cleans: many } }));
  check("earlier", text().includes("3 more cleans with calibration points") && !!byKey("beacon-points-bo_m7"), text());
  await open(status(BK("beacon_docked")));
  check("tag_off", !byKey("beacon-tag-off") && !byKey("beacon-points-undo") && text().includes("Nothing goes into calibration"), text());
  // The Atlas's line: before everything else, even with the program off.
  const a = L.atlasBeacon({ on: false, stuck: null, tag_off: true });
  check("tag_off", a && a.tagOff === true && a.headline === "Beacon fell off on last run" && a.first[0].act.action === "beacon_tag_back", a);
}

// Readings an earlier version held back as "not proven" (until 2026-12-15): the tag counts as on, so a clean's row says
// so without doubt, and one press, Add them, adds that clean's points by today's rules (robot_beacon_earlier {outing}).
{
  const rows = [{ outing: "bo_h", n: 1, readings: 9, why: { added: 1, tag: 6, covered: 2 }, level: "heavy", at: "2026-12-12T10:00:00+00:00", undone: false },
    { outing: "bo_k", n: 2, readings: 2, why: { added: 2 }, level: "heavy", at: "2026-12-11T10:00:00+00:00", undone: false },
    { outing: "bo_u", n: 3, readings: 9, why: { tag: 6 }, level: "heavy", at: "2026-12-10T10:00:00+00:00", undone: true }];
  const held = { ...BK("beacon_docked"), points: { level: "heavy", cleans: rows } };
  let asked = 0;
  const { hass, toasts } = await open(status(held), { answers: { robot_beacon_earlier: { ok: true, added: 4, cleans: [] } } });
  globalThis.confirm = () => { asked += 1; return true; };            // one press: nothing asked first
  check("held", text().includes("Not added: 6 held back by an earlier version, 2 where a point already lies close")
    && !text().includes("not proven"), text());
  const adds = all(sheet(), "button").filter(b => b.attributes && b.attributes["data-robovac"] === "beacon-points-add");
  check("held", adds.length === 1 && adds[0].textContent === "Add them", adds.map(b => b.textContent));
  await press(adds[0]);
  check("held", sentOf(hass, "robot_beacon_earlier").length === 1 && sentOf(hass, "robot_beacon_earlier")[0].outing === "bo_h" && asked === 0
    && toasts.some(([m, bad]) => m === "4 calibration points added" && !bad), { sent: hass.sent, toasts, asked });
  // Nothing more to add from it now (not among the earlier cleans today's rules would add from): said plainly.
  const { toasts: t2 } = await open(status(held), { answers: { robot_beacon_earlier: () => { throw Object.assign(new Error("gone"), { code: "not_found" }); } } });
  await press(byKey("beacon-points-add"));
  check("held", t2.some(([m]) => m === "Nothing more from that clean can be added now."), t2);
  // A clean the owner said had lost its tag (his own No, before 2026-12-15) is his answer: said so, no button. Nor one
  // whose Add them found nothing to add (review, 2026-12-17: a button that can never work).
  await open(status({ ...held, points: { level: "heavy", cleans: [
    { outing: "bo_n", n: 0, readings: 5, why: { said_off: 5 }, level: null, at: "2026-12-09T10:00:00+00:00", undone: false },
    { outing: "bo_m", n: 0, readings: 4, why: { tag: 4 }, level: null, at: "2026-12-08T10:00:00+00:00", undone: false, nothing_more: true }] } }));
  check("held", text().includes("Not added: 5 from a clean you said had lost its tag") && text().includes("Not added: 4 held back by an earlier version")
    && !byKey("beacon-points-add"), text());
  globalThis.confirm = () => true;
}

// It stopped on an error in a clean, and what PadSpan did (robot_home.py, 2026-12-15); its switch for other cleans.
{
  const at = "2026-11-03T17:56:38", x = { at, room: "Kitchen", error: "Brush", what: "no_move" };
  const said = L.troubleWords(x);
  check("trouble", /^Stopped with an error in Kitchen at .*Nov 3.*5:56.* \(Brush\)\. PadSpan sent it home, but it isn't moving\. It needs a hand where it stands\.$/.test(said), said);
  check("trouble", L.troubleWords({ ...x, room: "", error: "" }).startsWith("Stopped with an error at ") && !L.troubleWords({ ...x, error: "" }).includes("("), said);
  const now = L.troubleWords({ ...x, at: new Date().toISOString() });
  check("trouble", !/at [A-Z][a-z]{2} \d/.test(now), now);
  check("trouble", L.troubleWords(null) === "" && L.troubleWords({ ...x, what: "other" }) === "", said);
  const s0 = status(BK("beacon_docked"));
  const { hass } = await open({ ...s0, robot: { ...s0.robot, trouble: x, home_on_error_all: false } });
  check("trouble", byKey("trouble") && byKey("trouble").textContent === said, byKey("trouble") && byKey("trouble").textContent);
  const sw = byKey("home-on-error");
  check("trouble", sw && sw.attributes["aria-checked"] === "false", sw && sw.attributes);
  await press(sw);
  const got = sentOf(hass, "vacuum_robot_home_set");
  check("trouble", got.length === 1 && got[0].on === true, got);
}

// In German: the robot2 group's words (the robot group's until 2026-12-13), loaded with the rest as the panel does.
{
  const lang = await I.useLanguage({ language: "de" }, ["aboard2", "robot", "robot2"]);
  await open(status(BK("beacon_docked")));
  const de = text();
  check("german", lang === "de" && de.includes("Beacon-Verbesserungsprogramm") && de.includes("Letzte Reinigung: 3 Beacon-Messungen, +4 Min. 51 Sek. (16 % der Reinigung)")
    && btn("Beacon-Verbesserungsprogramm umgehen") && de.includes("Besuchte Prüfstellen: 7 von 8") && de.includes("Richtige Etage: 5 von 6 Stellen (44–97 %)")
    && de.includes("Diese Ergebnisse gelten für den Tag auf dem Saugroboter") && btn("Messungen herunterladen") && byKey("beacon-on").textContent === "An", de);
  check("german", !de.includes("Bypass beacon") && !de.includes("Last clean") && !de.includes("The robovac's tag at rest") && !de.includes("Survey spots"), de);
  await press(btn("Ergebniskarte zeigen"));
  check("german", byKey("beacon-map").textContent.includes("falscher Raum, richtige Etage") && btn("Ergebniskarte ausblenden"), byKey("beacon-map").textContent);
  await open(status(BK("beacon_reading"), { state: paused }));
  const r = text();
  check("german", r.includes("Pause für eine Beacon-Messung (2 von 3)") && r.includes("noch 45 s · Kitchen") && btn("Diese Messung überspringen")
    && r.includes("Diese Reinigung bisher: 2 Beacon-Messungen, +2 Min. 30 Sek. (14 %)"), r);
  await open(status(BK("beacon_auto_off")));
  check("german", text().includes("Ausgeschaltet: nach seiner ersten Beacon-Messung") && text().includes("Letzte Reinigung: 1 Beacon-Messung, +1 Min. 44 Sek."), text());
  const a = L.atlasBeacon(FIX("beacon/atlas_beacon_reading").beacon);
  check("german", a.headline === "Beacon-Messung" && a.first[0].text === "Überspringen" && a.line === "noch 45 s · Kitchen", a);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["aboard2", "robot", "robot2"]);
}

RC.closeRobovacCard();
console.log(JSON.stringify({ cases, failures }));
