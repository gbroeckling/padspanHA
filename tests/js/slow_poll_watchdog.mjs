// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The watchdog and the poll's "stale" with Low-power refresh on, RUN rather than read.
//
// Review 2026-12-23 (B1): at 30 or 60 s a poll comes only that often, but the watchdog still took 20 s with no
// render (30 s on Follow and Monitor) for a stall and rebuilt the screen outside the poll's guards, closing an open
// picker; Pure Live's 10 s "stale" was true at every poll, so it was rebuilt in full each time. Both now ask
// _pollLateMs: two polls missed is too long, never less than before.
//
// The real _startKeepAlive, _startDataPoll, _pollLateMs and _pollTick (same extraction as focus_guard_cap.mjs),
// on a clock of our own; every render the poll asks for lands.
//
// Run:  node tests/js/slow_poll_watchdog.mjs <panel.js path>

import { readFileSync } from "node:fs";

const PANEL = process.argv[2];
if (!PANEL) { console.error("usage: slow_poll_watchdog.mjs <panel.js>"); process.exit(2); }

const src = readFileSync(PANEL, "utf8").replace(/\r\n/g, "\n");
const ok = [], fail = [];

function extractMethod(name) {
  const re = new RegExp(`^\\s{2}(?:async\\s+)?${name}\\s*\\(`, "m");
  const m = re.exec(src);
  if (!m) throw new Error(`could not find method ${name}() in panel.js — renamed? update this test`);
  let p = src.indexOf("(", m.index), depth = 0, bodyStart = -1;
  for (let j = p; j < src.length; j++) {
    const c = src[j];
    if (c === "(") depth++;
    else if (c === ")") { depth--; if (!depth) { bodyStart = src.indexOf("{", j); break; } }
  }
  if (bodyStart < 0) throw new Error(`could not find the body of ${name}()`);
  depth = 0;
  for (let j = bodyStart; j < src.length; j++) {
    const c = src[j];
    if (c === "{") depth++;
    else if (c === "}") { depth--; if (!depth) return src.slice(m.index, j + 1); }
  }
  throw new Error(`unbalanced braces reading ${name}()`);
}

// Our clock and timers: setInterval runs when its time comes; setTimeout (the poll's 15 s race) never needs to.
let now = 1_000_000;
const intervals = [];
globalThis.performance = { now: () => now };
Date.now = () => now;
globalThis.setInterval = (fn, ms) => { intervals.push({ fn, ms, due: now + ms }); return intervals.length; };
globalThis.clearInterval = () => {};
globalThis.setTimeout = () => 0;
globalThis.document = { visibilityState: "visible", dispatchEvent() {}, addEventListener() {}, querySelector: () => null };
globalThis.window = { dispatchEvent() {}, addEventListener() {} };
console.warn = () => {};

const METHODS = ["_startKeepAlive", "_startDataPoll", "_pollLateMs", "_pollTick"];
const proto = new Function(`return { ${METHODS.map(extractMethod).join(",\n")} };`)();

async function panel(view, settings, { rendersLand = true } = {}) {
  const p = Object.assign(Object.create(proto), {
    isConnected: true, _hass: {}, _lastGoodRender: now,
    state: { view, dataMode: "live", _dataModeKnown: true, settings, live: {}, timing: {},
             maps: { list: [{ id: "m" }] }, model: { floors: [{ id: "f" }] } },
    $content: { isConnected: true, children: [1], getBoundingClientRect: () => ({ height: 500 }) },
    forced: 0, polled: 0, rebuilt: 0,
    _scheduleRender(fromPoll) {
      if (fromPoll === true) this.polled++; else this.forced++;
      if (rendersLand) this._lastGoodRender = now;
    },
    connectedCallback() { this.rebuilt++; }, addEventListener() {},
    _ensureShadowDom: () => false, _retryDataMode() {}, _sampleSettingsTick() {}, _refreshAll() {},
    _getMapsList: async () => {}, _getModel: async () => {}, _getLiveSnapshot: async () => {},
    _getStatus: async () => {}, _fetchSettings: async () => {}, _getVersionInfo: async () => {},
    _checkBuild() {}, _updateBadges() {}, _updateStatusDot() {},
  });
  p._startDataPoll();
  await run(3000);            // the watchdog's ticks do not fall on the poll's
  p._startKeepAlive();
  return p;
}

async function run(ms) {
  for (const end = now + ms; now < end;) {
    now += 1000;
    for (const t of intervals) {
      if (now >= t.due) { t.due += t.ms; t.fn(); for (let i = 0; i < 20; i++) await Promise.resolve(); }
    }
  }
}

for (const lowS of [30, 60]) {
  for (const view of ["overview", "purelive", "follow", "monitor"]) {
    intervals.length = 0;
    const p = await panel(view, { low_power_refresh_s: lowS });
    await run(300_000);
    const label = `${view} at ${lowS} s, 5 minutes of good polls`;
    if (p.forced === 0 && p.rebuilt === 0 && p.polled >= 1) ok.push(`${label}: no forced render`);
    else fail.push(`${label}: forced=${p.forced} rebuilt=${p.rebuilt} polled=${p.polled}`);
  }
}

// The watchdog still sees a real stall: renders that never land are forced once two polls are missed.
for (const [lowS, view, within] of [[60, "overview", 130_000], [0, "overview", 25_000], [0, "follow", 35_000]]) {
  intervals.length = 0;
  const p = await panel(view, { low_power_refresh_s: lowS }, { rendersLand: false });
  await run(within);
  if (p.forced > 0) ok.push(`${view} at ${lowS || "5"} s, renders never land: forced within ${within / 1000} s`);
  else fail.push(`${view} at ${lowS || "5"} s, renders never land: no forced render in ${within / 1000} s`);
}

for (const o of ok) console.log("ok   " + o);
for (const f of fail) console.log("FAIL " + f);
process.exit(fail.length ? 1 : 0);
