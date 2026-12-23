// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A first screen's files, named up front (graphics review 2026-12-05, item 9: faster first open).
//
// Every PadSpan file is loaded with a dynamic import, so the ?b= stamp of the page's own address carries down the
// tree (docs/06_UI_CACHE_BUSTING.md). The cost: a browser finds a file only once the file that imports it has arrived
// and run, so a first open waited a round trip for every level of the tree, and the levels were deep (files awaited
// their imports one after another). The reviewers measured, at 100 ms a round trip, 8.4 s to the 3D Atlas's first
// frame and 2.4 s to the Overview's map.
//
// preloadFiles(files) adds a <link rel="modulepreload"> for each file, so the browser asks for them all at once; the
// imports then find them already there, and still run in their own order. A preload's address must be the import's
// exactly, stamp and all (`views/x.js?b=<stamp>`), or the browser fetches the file twice: each is made here from this
// file's own query, which is the stamp every import below a page passes on (panel.js, lights_panel.js and
// views/live_aboard.js import this file stamped as they import everything else).
//
// Each page holds its own list (_FIRST_OPEN), of what it loads as it starts and nothing more: the Overview's
// (panel.js), the flat Atlas's (lights_panel.js) and what the 3D view adds to it (views/live_aboard.js, so only where
// 3D really opens). Naming the panel's later views up front as well made the Overview slower (they queued ahead of
// the files its first draw was waiting for), so those load after the first draw (panel.js _afterFirstDraw).
// tests/test_first_open.py works each list out from the imports and holds it equal. Paths are from www/padspan-ha/.
//
// No imports: the pages load this first, beside their first awaited import, and nothing waits for it.
//
// And how long a first screen took to draw, for the opt-in report (client_load:<entry>:<bucket>, 2026-12-22, the
// graphics review's G7; telemetry.py CLIENT_LOAD_ENTRIES and CLIENT_LOAD, held equal by tests/test_perf_memory.py):
// the Overview's map (panel.js), the flat Atlas's map card (lights_panel.js), the 3D house's first frame
// (views/live_aboard.js). Timed from navigation when PadSpan's page began soon after it (a page opened on PadSpan:
// Home Assistant's own start is part of the wait), else from when that page began (a click into PadSpan in a Home
// Assistant open for a while would count the time spent elsewhere). Only for a screen the page opened on: one a
// person asked for later (the page touched first) is not a first open. Each entry once per page load. What every
// copy of this file must agree on (the page's start, a touch, what was sent) is kept on the window.

const STAMP = new URL(import.meta.url).search;
const ROOT = new URL("./", import.meta.url);
const _asked = new Set();   // addresses already named on this page: each once, whichever page named it first

/** Name `files` (paths from www/padspan-ha/) to the browser now, each at the address its import asks for. */
export function preloadFiles(files) {
  if (!Array.isArray(files) || typeof document === "undefined" || !document.head) return;
  for (const path of files) {
    const href = new URL(path + STAMP, ROOT).href;
    if (_asked.has(href)) continue;
    _asked.add(href);
    const link = document.createElement("link");
    link.rel = "modulepreload";
    link.href = href;
    document.head.appendChild(link);
  }
}

export const CLIENT_LOAD_ENTRIES = ["overview", "atlas_flat", "atlas_3d"];
export const CLIENT_LOAD = ["lt1", "1_3", "3_6", "6up"];
const SOON_MS = 15000;        // a page that began this soon after navigation was opened on PadSpan

/** CLIENT_LOAD's bucket for a load time in milliseconds. */
export function loadBucket(ms){
  const s = ms / 1000;
  return s < 1 ? "lt1" : s < 3 ? "1_3" : s < 6 ? "3_6" : "6up";
}

/** A page module says when it began (Date.now() at its start); the earliest is the page's. */
export function notePageStart(ms){
  if (Number.isFinite(ms) && !(globalThis.__padspanPageStart <= ms)) globalThis.__padspanPageStart = ms;
}

/** A press or a click on a PadSpan page: from its own handlers (panel.js, lights_panel.js), so this file hangs
 *  nothing on the window. */
export function noteTouched(){ globalThis.__padspanTouched = true; }
/** Nothing on the page pressed or clicked yet: what is drawing now is what the page opened on. */
export function untouched(){ return !globalThis.__padspanTouched; }

/** Milliseconds from the start a person waited from (see above) to `now` (both epoch ms). */
export function loadMs(now = Date.now(), origin = globalThis.performance && performance.timeOrigin,
                       start = globalThis.__padspanPageStart){
  const began = Number.isFinite(start) ? start : now;
  const from = Number.isFinite(origin) && began - origin <= SOON_MS ? Math.min(origin, began) : began;
  return Math.max(0, now - from);
}

/** client_load:<entry>:<bucket> the first time `entry` is drawn on this page, else null. */
export function loadWord(entry, now = Date.now()){
  if (!CLIENT_LOAD_ENTRIES.includes(entry)) return null;
  const sent = globalThis.__padspanLoadSent || (globalThis.__padspanLoadSent = new Set());
  if (sent.has(entry)) return null;
  sent.add(entry);
  return `client_load:${entry}:${loadBucket(loadMs(now))}`;
}
