// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// What a screen running PadSpan can do, for the opt-in usage report.
//
// 2026-10-05: whether a low-memory machine has to give up the Atlas or
// the 3D house "must be clear before anyone pays for pro", and the minimum
// requirements need the screen's half too — the Home Assistant machine's
// numbers (perf_sampler.py) cannot say whether the tablet on the wall keeps
// up. So, while a panel is on screen and the report is on:
//
//   once a minute   client_fps:<view>:<bucket>   frames per second over 3 s
//                   client_heap:<view>:<bucket>  JavaScript heap (Chromium only)
//   once per load   client_dev:<word>            the browser's own coarse memory
//                                                figure, CPU threads, WebGL 2,
//                                                touch
//
// <view> is "sim" when the 3D house is drawing (a three.js canvas covering a
// good part of the screen), else what the caller says ("atlas" or "other").
// The fps event is also the panel's heartbeat: the backend counts Home
// Assistant's load by the view on screen from it (perf_sampler.note_view),
// and, with the screen's id, how many minutes each screen showed PadSpan
// (telemetry.note_screen_minute: the report says the busiest one's only).
// Buckets from fixed lists only — telemetry.CLIENT_* holds the same lists
// (tests/test_telemetry.py keeps them equal). Nothing is measured while the
// report is off, the page is hidden or the panel is not in the document.
//
// The page words (2026-12-22, the graphics review's decision D4; the owner's
// pick, "Also a GPU family"). client_fps above keeps its meaning; beside it,
// from the same 3 s window, by the page on screen (CLIENT_PAGES, pageWord):
//
//   once a minute   client_fps_view:<page>:<bucket>  frames per second, buckets as client_fps
//                   client_busy:<page>:<bucket>      the share of the main thread taken, from
//                                                    how late a 10 ms timer ran (every engine)
//   once per load   client_dev:engine_<engine>       chromium, webkit or gecko, by feature tests
//                   client_dev:gpu_<family>          the graphics chip's maker family, from the
//                                                    WebGL renderer string (gpuFamily)
//
// The page is what the screen shows, said by the caller: its view, the
// Overview's map form (views/overview.js marks its map with it), the Atlas
// wherever it is the page; flat or 3D by the 3D house's canvas on screen.
// Only from a caller that reports the page (the Atlas inside the panel's
// Overview leaves it to the panel), so each page load counts once. Never a
// page address, a GPU model or a browser string: the renderer string is read
// in a throwaway WebGL context, released at once, and only its family leaves.

export const CLIENT_VIEWS = ["atlas", "sim", "other"];
export const CLIENT_FPS = ["lt10", "10_24", "24_45", "45up"];
export const CLIENT_HEAP = ["lt128m", "128_256m", "256_512m", "512m_1g", "1g_up"];
export const CLIENT_DEV = ["mem_lt1g", "mem_1g", "mem_2g", "mem_4g", "mem_8g_up", "mem_unknown",
                           "cores_1_2", "cores_3_4", "cores_5_8", "cores_9_up", "cores_unknown",
                           "webgl2_yes", "webgl2_no", "touch_yes", "touch_no", "lastrep_yes", "lastrep_no",
                           "engine_chromium", "engine_webkit", "engine_gecko",
                           "gpu_intel", "gpu_amd", "gpu_nvidia", "gpu_apple", "gpu_mali", "gpu_adreno", "gpu_software", "gpu_other"];
// The page words' pages, and the main thread's share in buckets (% of the window).
export const CLIENT_PAGES = ["overview_house", "overview_flat", "overview_grid", "purelive", "training", "traceback",
                             "calibration", "atlas_flat", "atlas_3d", "mapping", "other"];
export const CLIENT_BUSY = ["lt10", "10_30", "30_60", "60up"];
// The Atlas's own poll (lights_panel.js _poll, notePoll): the median of each
// minute's, flat or 3D by the 3D house's canvas on screen, in ms
// (atlas_poll:<look>:<bucket>; telemetry.py ATLAS_POLL_MS).
export const ATLAS_POLL_MS = ["lt20", "20_50", "50_100", "100up"];
// The screen it runs on, in buckets (2026-10-21, for 4K walls): its resolution
// in device pixels by the long side, orientation, pixel density, what kind of
// screen (by its pointer and size) and whether the computer has more than one
// monitor. Never the screen's exact size. client_screen_seen is counted once
// per screen per report window by Home Assistant (a random id kept in this
// browser, ws_telemetry.py), so the report can say how many screens a house runs.
export const CLIENT_SCREEN = ["res_lt720", "res_720", "res_1080", "res_1440", "res_4k", "res_5k_up",
                              "orient_land", "orient_port", "dpr_1", "dpr_1_5", "dpr_2", "dpr_3_up",
                              "kind_phone", "kind_tablet", "kind_desktop", "kind_large",
                              "screens_1", "screens_2up", "screens_unknown"];

const PERIOD_MS = 60000;
const MEASURE_MS = 3000;
const FIRST_MS = 20000;          // after the panel settles, not during its first render
const SIM_SHARE = 0.15;          // a three.js canvas this much of the window is the 3D house
const BUSY_TICK_MS = 10;         // the timer whose lateness says how busy the main thread is
const BUSY_SLACK_MS = 2;         // that much late is an idle page's timer, not work

export function fpsBucket(fps){
  return fps < 10 ? "lt10" : fps < 24 ? "10_24" : fps < 45 ? "24_45" : "45up";
}

/** CLIENT_BUSY's bucket for a share of the main thread (0..1). */
export function busyBucket(share){
  const p = share * 100;
  return p < 10 ? "lt10" : p < 30 ? "10_30" : p < 60 ? "30_60" : "60up";
}

/** ATLAS_POLL_MS's bucket for the middle of a minute's poll times (ms). */
export function pollBucket(times){
  const s = (times || []).filter(Number.isFinite).sort((a, b) => a - b);
  if (!s.length) return null;
  const ms = s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
  return ms < 20 ? "lt20" : ms < 50 ? "20_50" : ms < 100 ? "50_100" : "100up";
}

/** The main thread's share taken over a run of a BUSY_TICK_MS timer, from
 *  the gaps between its runs: whatever a run came late by, the thread was
 *  doing something else. Late against the window's shortest gap (at least
 *  the tick, at most two: a browser whose timers keep a coarser step, as
 *  some do on battery, is not busy for it), and only past the slack an idle
 *  page's timer has. A lower bound, led by long tasks: work in pieces
 *  shorter than the tick is mostly unseen. */
export function busyShare(gaps, tickMs = BUSY_TICK_MS, slackMs = BUSY_SLACK_MS){
  const gs = (gaps || []).filter(g => g >= 0);
  if (!gs.length) return 0;
  const base = Math.min(Math.max(Math.min(...gs), tickMs), 2 * tickMs);
  let total = 0, late = 0;
  for (const g of gs) {
    total += g;
    if (g - base > slackMs) late += g - base;
  }
  return total > 0 ? Math.min(1, late / total) : 0;
}

/** The page word (CLIENT_PAGES) for what the screen shows: `page` the panel's
 *  view id, or "atlas" wherever the Atlas is the page (the sidebar Atlas,
 *  Mapping → Atlas, the Atlas as Overview); `form` the Overview's map form
 *  on screen (views/overview.js: house, house_empty, flat, room_grid,
 *  floor_plan); `sim` the 3D house drawing (simOnScreen). */
export function pageWord(page, form, sim){
  if (page === "atlas") return sim ? "atlas_3d" : "atlas_flat";
  if (page === "overview") {
    return form === "house" || form === "house_empty" ? "overview_house" : form === "flat" ? "overview_flat"
      : form === "room_grid" || form === "floor_plan" ? "overview_grid" : "other";   // no map drawn (yet)
  }
  if (page === "maps") return "mapping";
  return ["purelive", "training", "traceback", "calibration"].includes(page) ? page : "other";
}

/** client_dev's engine word, by feature tests; the user agent's engine token
 *  only when none of them says. Null when nothing does. */
export function engineWord(win){
  try {
    if (!win) return null;
    if ("mozInnerScreenX" in win) return "engine_gecko";
    if (typeof win.GestureEvent !== "undefined") return "engine_webkit";   // Safari, and every browser on an iPhone or iPad
    if (win.chrome || "webkitRequestFileSystem" in win) return "engine_chromium";
    const ua = String((win.navigator && win.navigator.userAgent) || "");
    if (/Firefox\//.test(ua)) return "engine_gecko";
    if (/Chrome\/|Chromium\//.test(ua)) return "engine_chromium";
    if (/AppleWebKit\//.test(ua)) return "engine_webkit";
  } catch (_) { /* a browser that won't say */ }
  return null;
}

// What a browser answers when it won't name the chip.
const _MASKED = /^(webkit webgl|mozilla|generic renderer)$/i;

/** The maker family of the chip a WebGL renderer string names: intel, amd,
 *  nvidia, apple, mali, adreno, software (drawn by the processor:
 *  SwiftShader, llvmpipe, Microsoft Basic Render…) or other (a real chip of
 *  another maker); null when the string names none. Only the family is
 *  ever sent. */
export function gpuFamily(renderer){
  const s = String(renderer || "").trim().toLowerCase();
  if (!s || _MASKED.test(s)) return null;
  if (/swiftshader|llvmpipe|softpipe|lavapipe|software|basic render|gdi generic/.test(s)) return "software";
  // Before Apple: a Mac's AMD, NVIDIA or Intel chip is named after "Apple" in Metal's string.
  if (/nvidia|geforce|quadro|tegra|\brtx\b|\bgtx\b/.test(s)) return "nvidia";
  if (/\bamd\b|radeon|\bati\b/.test(s)) return "amd";
  if (/intel|\biris\b|\buhd graphics|\bhd graphics/.test(s)) return "intel";
  if (/\bmali/.test(s)) return "mali";
  if (/adreno/.test(s)) return "adreno";
  if (/apple/.test(s)) return "apple";
  return "other";
}

/** The WebGL renderer string, from a throwaway context released at once
 *  (WEBGL_lose_context), or null: no WebGL, or the browser won't say. The
 *  plain RENDERER first (Firefox's, already coarse), the debug extension
 *  only where that is masked (Chromium, Safari). Stays in this function's
 *  caller: only gpuFamily's word leaves. */
export function rendererString(doc){
  let gl = null;
  try {
    const c = doc.createElement("canvas");
    gl = c.getContext("webgl") || c.getContext("experimental-webgl");
    if (!gl) return null;
    let r = gl.getParameter(gl.RENDERER);
    if (!r || _MASKED.test(String(r).trim())) {
      const dbg = gl.getExtension("WEBGL_debug_renderer_info");
      r = dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : null;
    }
    return r ? String(r) : null;
  } catch (_) {
    return null;
  } finally {
    try { const lose = gl && gl.getExtension("WEBGL_lose_context"); if (lose) lose.loseContext(); } catch (_) { /* gone anyway */ }
  }
}

export function heapBucket(bytes){
  const mb = bytes / 1048576;
  return mb < 128 ? "lt128m" : mb < 256 ? "128_256m" : mb < 512 ? "256_512m" : mb < 1024 ? "512m_1g" : "1g_up";
}

export function deviceWords(nav, hasWebGL2){
  const out = [];
  const m = Number(nav && nav.deviceMemory);
  out.push(!(m > 0) ? "mem_unknown" : m < 1 ? "mem_lt1g" : m < 2 ? "mem_1g" : m < 4 ? "mem_2g"
    : m < 8 ? "mem_4g" : "mem_8g_up");
  const c = Number(nav && nav.hardwareConcurrency);
  out.push(!(c > 0) ? "cores_unknown" : c <= 2 ? "cores_1_2" : c <= 4 ? "cores_3_4" : c <= 8 ? "cores_5_8"
    : "cores_9_up");
  out.push(hasWebGL2 ? "webgl2_yes" : "webgl2_no");
  out.push(Number(nav && nav.maxTouchPoints) > 0 ? "touch_yes" : "touch_no");
  return out;
}

/** The screen's words (CLIENT_SCREEN) for one window. */
export function screenWords(win){
  const out = [];
  const sc = (win && win.screen) || {}, dpr = Number(win && win.devicePixelRatio) || 1;
  const sw = Number(sc.width) || Number(win && win.innerWidth) || 0, sh = Number(sc.height) || Number(win && win.innerHeight) || 0;
  const L = Math.max(sw, sh) * dpr;
  out.push(L < 1280 ? "res_lt720" : L < 1920 ? "res_720" : L < 2560 ? "res_1080" : L < 3840 ? "res_1440" : L < 5120 ? "res_4k" : "res_5k_up");
  out.push(sw >= sh ? "orient_land" : "orient_port");
  out.push(dpr < 1.25 ? "dpr_1" : dpr < 1.75 ? "dpr_1_5" : dpr < 2.5 ? "dpr_2" : "dpr_3_up");
  const mq = (q) => { try { return !!(win.matchMedia && win.matchMedia(q).matches); } catch (_) { return false; } };
  const fine = mq("(pointer: fine)"), coarse = mq("(pointer: coarse)");
  const short = Math.min(sw, sh), long = Math.max(sw, sh);
  out.push(fine ? "kind_desktop" : coarse ? (short < 600 ? "kind_phone" : long >= 1600 && !(Number(win.navigator && win.navigator.maxTouchPoints) > 0) ? "kind_large" : "kind_tablet")
    : "kind_large");                                    // no pointer at all: a TV or a wall
  out.push(sc.isExtended === true ? "screens_2up" : sc.isExtended === false ? "screens_1" : "screens_unknown");
  return out;
}

/** A random id for this browser's screen, kept in localStorage; it goes only
 *  to Home Assistant, which counts it, keeps it only until the report's
 *  window ends, and never reports it. */
export function screenId(store){
  try {
    let id = store.getItem("padspan_screen_id");
    if (!/^[0-9a-f]{16}$/.test(id || "")) {
      id = Array.from({ length: 16 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
      store.setItem("padspan_screen_id", id);
    }
    return id;
  } catch (_) { return null; }
}

// Whether this panel's sensor states carry last_reported (a steady room's
// temperature stays fresh by it: lights_map.js gatherLights), or null with
// no sensor to tell by.
export function lastReportedWord(states){
  if (!states || typeof states !== "object") return null;
  for (const [eid, st] of Object.entries(states)) {
    if (eid.startsWith("sensor.") && st && typeof st === "object") return st.last_reported ? "lastrep_yes" : "lastrep_no";
  }
  return null;
}

// The 3D house on screen: a visible three.js canvas (three.js marks its own
// with data-engine) covering SIM_SHARE of the window, anywhere under `root`,
// shadow roots included.
export function simOnScreen(root, win){
  const area = Math.max(1, (win.innerWidth || 0) * (win.innerHeight || 0));
  const roots = [root];
  for (let i = 0; i < roots.length && i < 400; i++){
    const r = roots[i];
    if (!r || typeof r.querySelectorAll !== "function") continue;
    for (const c of r.querySelectorAll("canvas[data-engine]")){
      if (!String(c.getAttribute("data-engine") || "").startsWith("three.js")) continue;
      if (c.isConnected && c.clientWidth * c.clientHeight >= SIM_SHARE * area) return true;
    }
    for (const el of r.querySelectorAll("*")) if (el.shadowRoot) roots.push(el.shadowRoot);
  }
  return false;
}

function frameRate(ms){
  return new Promise((resolve) => {
    let frames = 0;
    let done = false;
    const t0 = performance.now();
    const finish = () => {
      if (done) return;
      done = true;
      resolve(frames * 1000 / Math.max(1, performance.now() - t0));
    };
    const step = (t) => {
      if (done) return;
      frames += 1;
      if (t - t0 >= ms) finish(); else requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    setTimeout(finish, ms + 1000);   // a page hidden mid-way: no frames, and dropped below
  });
}

// The main thread's share over `ms` (busyShare), or null when the page was
// hidden on the way (its timers are held back, which is not work).
function mainThreadBusy(ms){
  return new Promise((resolve) => {
    const gaps = [];
    const t0 = performance.now();
    let last = t0, done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    const step = () => {
      if (done) return;
      const now = performance.now();
      gaps.push(now - last);
      last = now;
      if (document.visibilityState !== "visible") finish(null);
      else if (now - t0 >= ms) finish(busyShare(gaps));
      else setTimeout(step, BUSY_TICK_MS);
    };
    setTimeout(step, BUSY_TICK_MS);
    setTimeout(() => finish(null), ms + 1000);   // held back that long: hidden, not measured
  });
}

// Start the probe for one panel. `viewClass()` says "atlas" or "other" for
// what the caller is showing; `enabled()` is the report switch; `send(name)`
// passes one event to the report; `page()` says what the screen shows for
// the page words ({ page, form }: pageWord), or null where another panel on
// the same page reports it. Returns { stop, notePoll(ms) }: notePoll is the
// Atlas's poll (atlas_poll, sent with the minute's tick).
export function startClientPerf({ root, viewClass, enabled, send, states, page }){
  let stopped = false;
  let polls = [];
  let busy = false;
  let devSent = false, screensSent = false;
  let timer = null;
  const visible = () => document.visibilityState === "visible" && (!root.host || root.host.isConnected);

  const tick = async () => {
    const minute = polls;                       // this minute's polls, whether or not it is measured
    polls = [];
    if (stopped || busy || !enabled() || !visible()) return;
    busy = true;
    try {
      if (!devSent){
        devSent = true;
        for (const w of deviceWords(navigator, typeof WebGL2RenderingContext !== "undefined")) send("client_dev:" + w);
        const lr = lastReportedWord(states ? states() : null);
        if (lr) send("client_dev:" + lr);
        if (page && page()) {
          const eng = engineWord(window);
          if (eng) send("client_dev:" + eng);
          const fam = gpuFamily(rendererString(document));
          if (fam) send("client_dev:gpu_" + fam);
        }
      }
      // Every tick, with the screen's id: Home Assistant counts a screen
      // once per report and forgets the ids with it, so a wall that runs for
      // weeks is in every report, and a reload isn't another screen.
      // Without an id (no storage), once per page as before.
      const sid = screenId(window.localStorage);
      if (sid || !screensSent){
        screensSent = true;
        for (const w of screenWords(window)) send("client_screen:" + w, sid ? { screen: sid } : undefined);
        if (sid) send("client_screen_seen", { screen: sid });
      }
      const [fps, busy] = await Promise.all([frameRate(MEASURE_MS), mainThreadBusy(MEASURE_MS)]);
      if (stopped || !enabled() || !visible()) return;
      const sim = simOnScreen(root, window);
      let view = sim ? "sim" : viewClass();
      if (!CLIENT_VIEWS.includes(view)) view = "other";
      // With the screen's id: Home Assistant adds up each screen's minutes,
      // and the report says only the busiest screen's (env.top_screen).
      send(`client_fps:${view}:${fpsBucket(fps)}`, sid ? { screen: sid } : undefined);
      const pg = page ? page() : null;
      if (pg) {
        const p = pageWord(pg.page, pg.form, sim);
        send(`client_fps_view:${p}:${fpsBucket(fps)}`);
        if (busy != null) send(`client_busy:${p}:${busyBucket(busy)}`);
      }
      const pb = pollBucket(minute);
      if (pb) send(`atlas_poll:${sim ? "3d" : "flat"}:${pb}`);
      const heap = performance && performance.memory && performance.memory.usedJSHeapSize;
      if (heap > 0) send(`client_heap:${view}:${heapBucket(heap)}`);
    } catch (_e) {
      // the probe must never be the error
    } finally {
      busy = false;
    }
  };

  const first = setTimeout(() => { tick(); timer = setInterval(tick, PERIOD_MS); }, FIRST_MS);
  return {
    stop(){
      stopped = true;
      clearTimeout(first);
      if (timer) clearInterval(timer);
    },
    notePoll(ms){ if (Number.isFinite(ms) && polls.length < 120) polls.push(ms); },
  };
}
