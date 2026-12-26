// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The graphics review's report words (2026-12-22, decision D4) in client_perf.js
// and iso_motion.js: the page word, the busy share, the engine and the GPU
// family, and a whole probe run on a pretend clock (a page with nothing to do,
// one drawing 100 ms frames, one long task, a browser whose timers keep a
// 15.6 ms step, the Atlas inside the panel's Overview).
//
// usage: gfx_report_words.mjs <www/padspan-ha dir>
// prints one JSON line.

import { pathToFileURL } from "node:url";
import { join } from "node:path";

const WWW = process.argv[2];
const realImmediate = setImmediate;

// ── a pretend clock and event loop: one thread, timers in due order ─────────
let now = 0, seq = 0, step = 0, work = 0;
let timers = [];
globalThis.performance = { now: () => now };
globalThis.setTimeout = (fn, ms = 0) => {
  const id = ++seq;
  let due = now + Math.max(0, Number(ms) || 0);
  if (step) due = Math.ceil(due / step) * step;           // a browser whose timers keep a coarser step
  timers.push({ id, due, fn });
  return id;
};
globalThis.clearTimeout = (id) => { timers = timers.filter(t => t.id !== id); };
globalThis.setInterval = () => 0;
globalThis.clearInterval = () => {};
// A frame every 16.7 ms after the last one ends; `work` ms of drawing in each.
globalThis.requestAnimationFrame = (cb) => setTimeout(() => { now += work; cb(now); }, 16.7);
globalThis.document = { visibilityState: "visible", createElement: () => canvasFor(glNow) };
const store = { v: {}, getItem(k) { return this.v[k] ?? null; }, setItem(k, x) { this.v[k] = x; } };

async function runLoop(until) {
  while (timers.length) {
    await new Promise(r => realImmediate(r));          // the probe's awaits go on between timers
    timers.sort((a, b) => a.due - b.due || a.id - b.id);
    const t = timers.shift();
    if (t.due > until) break;
    now = Math.max(now, t.due);
    t.fn();
  }
  for (let i = 0; i < 5; i++) await new Promise(r => realImmediate(r));
  timers = [];
}

// A fake WebGL: its renderer strings, and whether the context was given back.
let glNow = null;
const lost = [];
function fakeGl({ renderer, unmasked, debugExt = true }) {
  const asked = [];
  return {
    RENDERER: 0x1F01, asked,
    getParameter(p) { return p === 0x1F01 ? renderer : p === 0x9246 ? unmasked : null; },
    getExtension(name) {
      asked.push(name);
      if (name === "WEBGL_debug_renderer_info") return debugExt ? { UNMASKED_RENDERER_WEBGL: 0x9246 } : null;
      if (name === "WEBGL_lose_context") return { loseContext: () => lost.push(renderer) };
      return null;
    },
  };
}
function canvasFor(gl) { return { getContext: (k) => (k === "webgl" ? gl : null) }; }

const M = await import(pathToFileURL(join(WWW, "client_perf.js")).href);
const IM = await import(pathToFileURL(join(WWW, "views", "iso_motion.js")).href);
const FO = await import(pathToFileURL(join(WWW, "first_open.js")).href);
const H = await import(pathToFileURL(join(WWW, "views", "live_aboard_house.js")).href);

// ── the pure parts ──────────────────────────────────────────────────────────
const gpu = {};
for (const [k, r] of Object.entries({
  chrome_intel: "ANGLE (Intel, Intel(R) UHD Graphics 620 (0x00005917) Direct3D11 vs_5_0 ps_5_0, D3D11)",
  chrome_nvidia: "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)",
  chrome_amd: "ANGLE (AMD, AMD Radeon(TM) Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)",
  mac_amd_metal: "ANGLE (Apple, ANGLE Metal Renderer: AMD Radeon Pro 5500M, Unspecified Version)",
  mac_ati: "ANGLE (ATI Technologies Inc., AMD Radeon Pro 560 OpenGL Engine, OpenGL 4.1)",
  mac_m1: "ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Pro, Unspecified Version)",
  safari: "Apple GPU",
  firefox_intel: "Intel(R) HD Graphics 400, or similar",
  linux_mesa_intel: "Mesa Intel(R) Xe Graphics (TGL GT2)",
  android_mali: "Mali-G78",
  android_adreno: "ANGLE (Qualcomm, Adreno (TM) 640, OpenGL ES 3.2)",
  swiftshader: "ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)",
  llvmpipe: "llvmpipe (LLVM 15.0.7, 256 bits)",
  basic_render: "ANGLE (Microsoft, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0, D3D11)",
  raspberry_pi: "V3D 4.2",
  powervr: "PowerVR Rogue GE8320",
  masked_webkit: "WebKit WebGL",
  masked_mozilla: "Mozilla",
  empty: "",
  none: null,
})) gpu[k] = M.gpuFamily(r);

const engine = {
  firefox: M.engineWord({ mozInnerScreenX: 0, navigator: { userAgent: "Mozilla/5.0 Gecko/20100101 Firefox/133.0" } }),
  safari: M.engineWord({ GestureEvent: function () {}, navigator: { userAgent: "Mozilla/5.0 AppleWebKit/605.1.15 Version/18.1 Safari/605.1.15" } }),
  ios_chrome: M.engineWord({ GestureEvent: function () {}, chrome: {}, navigator: { userAgent: "Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 CriOS/131.0 Mobile/15E148 Safari/604.1" } }),
  chrome: M.engineWord({ chrome: {}, navigator: { userAgent: "Mozilla/5.0 AppleWebKit/537.36 Chrome/131.0 Safari/537.36" } }),
  webview_ua_only: M.engineWord({ navigator: { userAgent: "Mozilla/5.0 (Linux; Android 13; wv) AppleWebKit/537.36 Version/4.0 Chrome/131.0 Mobile Safari/537.36" } }),
  nothing: M.engineWord({ navigator: {} }),
  no_window: M.engineWord(null),
};

const pages = {};
for (const [k, args] of Object.entries({
  ov_house: ["overview", "house", false], ov_empty: ["overview", "house_empty", false], ov_flat: ["overview", "flat", false],
  ov_grid: ["overview", "room_grid", false], ov_plan: ["overview", "floor_plan", false], ov_nomap: ["overview", "", false],
  atlas_flat: ["atlas", undefined, false], atlas_3d: ["atlas", undefined, true], purelive: ["purelive", "house", false],
  training: ["training", "", false], traceback: ["traceback", "", false], calibration: ["calibration", "", false],
  mapping: ["maps", "", false], settings: ["settings", "", false], sim_elsewhere: ["devices", "", true],
})) pages[k] = M.pageWord(...args);

const busy = {
  idle: M.busyShare(Array(300).fill(10.4)),
  coarse_timer: M.busyShare(Array(200).fill(15.6)),
  one_long_task: M.busyShare([...Array(200).fill(10), 1010]),
  heavy: M.busyShare(Array(50).fill(60)),
  empty: M.busyShare([]),
  buckets: [0, 0.099, 0.1, 0.29, 0.3, 0.59, 0.6, 1].map(M.busyBucket),
  load: [0, 999, 1000, 2999, 3000, 5999, 6000, 60000].map(FO.loadBucket),
  poll: [[], [5, 30, 12], [10, 30, 40, 90], [49.9], [50], [99], [100, 400, 2]].map(M.pollBucket),
};

// ── first_open.js: how long a first screen took ─────────────────────────────
const T0 = 1_800_000_000_000;
const first = {
  opened_on_padspan: FO.loadMs(T0 + 4000, T0, T0 + 2500),        // HA's own start counts: from navigation
  clicked_in_later: FO.loadMs(T0 + 3_600_000 + 1200, T0, T0 + 3_600_000),   // HA open an hour: from the page's start
  no_start_said: FO.loadMs(T0 + 500, T0, undefined),
  no_origin: FO.loadMs(T0 + 700, undefined, T0),
};
globalThis.__padspanPageStart = undefined;
FO.notePageStart(T0 + 900); FO.notePageStart(T0 + 300); FO.notePageStart(T0 + 600); FO.notePageStart(NaN);
first.earliest_start = globalThis.__padspanPageStart - T0;
first.untouched_before = FO.untouched();
globalThis.__padspanTouched = true;
first.untouched_after = FO.untouched();
delete globalThis.__padspanTouched;
// Drawn 500 ms after the earliest start, on the harness's own clock: the real one passed T0 on 2027-01-15 and made
// it "6up".
first.words = [FO.loadWord("atlas_flat", T0 + 800), FO.loadWord("atlas_flat", T0 + 800), FO.loadWord("kitchen", T0 + 800)];

// ── live_aboard_house.js: the 3D counters' runs and words ───────────────────
const said = [];
const fr = H.frameRuns(w => said.push(w));
for (let n = 1; n <= 31; n++) fr.drawn(n, n * 16.7);           // 31 frames back to back: 30 gaps of 16.7 ms
fr.drawn(40, 900);                                             // not the next display frame: that run ends
for (let n = 41; n <= 50; n++) fr.drawn(n, 900 + (n - 40) * 40); // ten more, a run too short to count
fr.end();
for (let n = 60; n <= 100; n++) fr.drawn(n, n * 50);           // 41 at 50 ms, ended by end()
fr.end();
const frames = said.splice(0);
const amb = H.ambientRuns(w => said.push(w));
amb.note(0, { rain: true });
amb.note(1000, { rain: true, pulse: true });
amb.note(4000, { rain: true });                                // the pulse stopped after 3 s
amb.note(30 * 60000, { rain: true, people: true });
amb.end(30 * 60000 + 125 * 60000);                             // the view let go: both runs end
const ambient = said.splice(0);
const house = {
  frames, ambient,
  quality: [H.qualityWord("high", 12), H.qualityWord("high", 20), H.qualityWord("high", 26), H.qualityWord("low", 9), H.qualityWord(null)],
  frame: [5, 16.9, 17, 33.9, 34, 66.9, 67].map(H.frameBucket),
  rebuild: [10, 99, 100, 249, 250, 499, 500].map(H.rebuildBucket),
  ambientB: [0, 59999, 60000, 599999, 600000, 3599999, 3600000].map(H.ambientBucket),
  gfx: H.GFX_EVENTS, fallbacks: H.HOUSE3D_FALLBACK_KINDS,
  counted: (() => { const out = []; H.countHouse3d("house3d_frame:lt17", w => out.push(w)); H.countHouse3d("house3d_frame:16", w => out.push(w)); return out; })(),
};

const renderer = {};
glNow = fakeGl({ renderer: "WebKit WebGL", unmasked: "ANGLE (NVIDIA, NVIDIA GeForce GTX 1080 Direct3D11 vs_5_0 ps_5_0, D3D11)" });
renderer.chromium = [M.rendererString(document), glNow.asked.slice()];
glNow = fakeGl({ renderer: "Intel(R) HD Graphics, or similar", unmasked: null });
renderer.firefox = [M.rendererString(document), glNow.asked.slice()];
glNow = fakeGl({ renderer: "WebKit WebGL", unmasked: null, debugExt: false });
renderer.masked_no_ext = [M.rendererString(document), glNow.asked.slice()];
glNow = null;
renderer.no_webgl = [M.rendererString(document), []];
renderer.throws = [M.rendererString({ createElement: () => { throw new Error("no canvas"); } }), []];
renderer.lost = lost.slice();

const spots = (pts) => ({ querySelectorAll: (q) => (q === "circle" ? pts.map(([x, y]) => ({ getAttribute: (a) => String(a === "cx" ? x : y) })) : []) });
const before = IM.drawnSpots(spots([[10, 10], [10, 10], [50, 60], [200, 30]]));
const moves = {
  same: IM.spotsMoved(before, IM.drawnSpots(spots([[10, 10], [50, 60], [200, 30]]))),
  one_moved: IM.spotsMoved(before, IM.drawnSpots(spots([[10, 10], [50, 60], [210, 30]]))),
  one_left: IM.spotsMoved(before, IM.drawnSpots(spots([[10, 10], [50, 60]]))),
  one_came: IM.spotsMoved(before, IM.drawnSpots(spots([[10, 10], [50, 60], [200, 30], [90, 90]]))),
  rings_count_once: before.size,
  no_element: IM.drawnSpots(null).size,
};

// ── whole probe runs on the pretend clock ───────────────────────────────────
const threeCanvas = { getAttribute: () => "three.js r170", isConnected: true, clientWidth: 1920, clientHeight: 1080 };
const rootWith = (canvases) => ({ host: { isConnected: true }, querySelectorAll: (q) => (q === "canvas[data-engine]" ? canvases : []) });
async function probe({ page, root = rootWith([]), w = 0, coarse = 0, longTaskAt = null, gl = null, win = {}, polls = [] }) {
  now = 0; seq = 0; timers = []; work = w; step = coarse; glNow = gl;
  globalThis.window = { localStorage: store, innerWidth: 1920, innerHeight: 1080, devicePixelRatio: 1,
    screen: { width: 1920, height: 1080 }, matchMedia: () => ({ matches: false }), navigator: {}, ...win };
  if (longTaskAt != null) setTimeout(() => { now += 1200; }, longTaskAt);
  const sent = [];
  const p = M.startClientPerf({ root, viewClass: () => "other", enabled: () => true, send: (n) => sent.push(n), page });
  for (const ms of polls) p.notePoll(ms);                      // the Atlas's polls before the minute's tick
  await runLoop(60000);
  p.stop();
  return sent.filter(n => !n.startsWith("client_screen"));
}
const runs = {
  idle_overview_flat: await probe({ page: () => ({ page: "overview", form: "flat" }), win: { GestureEvent: function () {} },
                                    gl: fakeGl({ renderer: "WebKit WebGL", unmasked: "Apple GPU" }) }),
  heavy_atlas_3d: await probe({ page: () => ({ page: "atlas" }), root: rootWith([threeCanvas]), w: 100 }),
  long_task_traceback: await probe({ page: () => ({ page: "traceback" }), longTaskAt: 21000 }),
  coarse_timers_purelive: await probe({ page: () => ({ page: "purelive", form: "house" }), coarse: 15.6 }),
  embedded_atlas: await probe({ page: () => null, win: { chrome: {} }, gl: fakeGl({ renderer: "WebKit WebGL", unmasked: "Mali-G57" }) }),
  no_page_option: await probe({}),
  atlas_flat_polls: await probe({ page: () => ({ page: "atlas" }), polls: [12, 31, 28, 70, 25] }),
  atlas_3d_polls: await probe({ page: () => ({ page: "atlas" }), root: rootWith([threeCanvas]), polls: [140, 90, 120] }),
};

console.log(JSON.stringify({ gpu, engine, pages, busy, renderer, moves, runs, first, house,
  lists: { pages: M.CLIENT_PAGES, busy: M.CLIENT_BUSY, dev: M.CLIENT_DEV, load: FO.CLIENT_LOAD, loadEntries: FO.CLIENT_LOAD_ENTRIES,
           poll: M.ATLAS_POLL_MS } }));
