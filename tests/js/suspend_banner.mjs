// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Overview's suspend banner after "Resume Normal", RUN rather than read.
//
// Review round 6, 2026-09-23: the poll that saw suspended=false recorded
// the new state BEFORE the 3 s interaction guard returned — and the click on
// "Resume Normal" is itself an interaction — so the rebuild was skipped and
// every later poll took the in-place path: the banner stayed up for good.
// Same extraction technique as focus_guard_cap.mjs.
//
// Run:  node tests/js/suspend_banner.mjs <panel.js path>

import { readFileSync } from "node:fs";

const src = readFileSync(process.argv[2], "utf8");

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

const render = new Function(`const obj = { ${extractMethod("_renderCurrentView")} }; return obj._renderCurrentView;`)();
// What the poll updates in place (the map's dots among them), as panel.js does it.
const overviewPolled = new Function(`const obj = { ${extractMethod("_overviewPolled")} }; return obj._overviewPolled;`)();
let now = 1_000_000;
globalThis.performance = { now: () => now };
let dots = 0;                           // round 7: the dots keep moving while the rebuild waits
const p = {
  state: { view: "overview", live: { snapshot: { suspended: false } } },
  _lastSuspendState: true,              // the banner is showing
  _lastGoodRender: now,
  _lastUserInteraction: now - 1000,     // "Resume Normal" tapped 1 s ago
  // The map on screen, with its own updater (_overviewPolled finds it). Past
  // the guards means the full rebuild was reached (it checks the content is
  // still in the page); stop there.
  $content: { querySelectorAll: () => [{ _padspanPoll() { dots++; return 0; }, getAttribute: () => "house" }], get isConnected() { throw new Error("rendered"); } },
  shadowRoot: { querySelector: () => null },
  // 2026-11-13: each render first asks whether Setup is in the menu (owner's D4); not what this test is about.
  _setupInMenu: () => false, _setupMenuShown: false,
  // 2026-11-22: and whether UniFi Utopia's Wi-Fi survey is there (_wifiProbe); not what this test is about.
  _wifiProbe: () => {},
  // 2026-12-18: and a big crowd's held adverts (_mergeHeldAds, #91); not what this test is about.
  _mergeHeldAds: () => {},
  _viewDrawn: () => {},   // 2026-12-22: the view left lets go (Traceback's leave()); not this test's business
  _overviewPolled: overviewPolled,
  // 2026-12-22 (the report's D4): a poll that moved a marker is counted once, an update that threw as a patch error;
  // here nothing moves, and a throw is this test's failure.
  _telemetryOnce: () => {}, _patchError: (e) => { throw e; }, _loadNote: () => {},
};
globalThis.VIEWS = { overview: { liveMovedWord: () => null } };   // panel.js's own module table, as the poll reads it
const poll = () => {
  try { render.call(p, true); return "skipped"; }
  catch (e) { if (e.message === "rendered") return "rebuilt"; throw e; }
};
const first = poll();
const dotsWhileWaiting = dots;
now += 5000;
const later = poll();
process.stdout.write(JSON.stringify({ first, later, dotsWhileWaiting }) + "\n", () => process.exit(first === "skipped" && later === "rebuilt" && dotsWhileWaiting === 1 ? 0 : 1));   // exit only once the result is written (a pipe holds 64 KiB)
