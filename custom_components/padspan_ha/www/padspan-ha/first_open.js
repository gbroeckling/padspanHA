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
