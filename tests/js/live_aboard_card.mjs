// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard's Map / 3D switch in the shared Atlas card (views/lights_map.js),
// run for real under the DOM shim, with every module load recorded.
//
//   off       the card is byte-identical with the feature absent and off; on
//             but showing Map, the drawing is too and the switch is the only
//             new thing — in every layout, on both screens
//   gate      Pro only (PadSpan Pro and Bright Pro: the effective tier "pro"
//             in either edition): on but at tier free or bright is exactly
//             off — byte-identical, no switch, nothing loaded, even with 3D
//             picked
//   noImport  absent, off, or on but showing Map: live_aboard.js and three.js
//             are never loaded (every module load is recorded)
//   file      nothing reads or writes the 3D file (house3d_get / _edit) while
//             the feature is off, below Pro, or on but showing Map
//   silent    nothing is sent to the usage report while the feature is off
//   switch    on: the switch beside the zoom buttons, and in the rail on the
//             edge-to-edge layout
//   pick      each screen remembers Map or 3D, per browser
//   fallback  on and 3D with no WebGL2: three.js is never downloaded, the
//             flat Atlas stays, house3d_fallback:no_webgl is sent once and
//             remembered for this build, and the greyed 3D button says why in
//             the page; a screen remembered too slow in this session stays
//             flat with nothing loaded or sent, one remembered too slow for
//             the browser (as an older build kept it) is tried again, and a
//             new build tries again; a GL that throws is
//             house3d_fallback:error
//   retry     a tap on the greyed 3D button, or on the reason beside it,
//             forgets no WebGL or too slow and tries once more: failing
//             again, the reason is back (counted once all the same); able
//             now, the 3D view shows
//   heal      3D that stopped for something time can mend comes back by
//             itself on a later poll, a few times per page, waiting longer
//             each time: a code download that failed (asked again under
//             &retry=n, the 3D view's own files only: one copy of the panel's,
//             its words included), a lost context
//             never given back (the flat Atlas after 15 s; lost early, Auto
//             starts on Low next time, a later loss never counts), and on a
//             wall a screen kept too slow (elsewhere it waits for a tap); a
//             view that then runs an hour gets its tries back
//   pending   a 3D view still loading never mounts on a card from before the
//             feature was switched off
//   graphics off  a browser that has drawn Live Aboard (the view marks it as
//             it opens) and has no WebGL2 now says its graphics are switched
//             off and to restart it (on a wall, one line more), kept for the
//             session only, so a restarted browser looks again by itself; a
//             tap still tries again and forgets it; one that never drew keeps
//             today's words, kept for the browser. The line is counted
//             (house3d_gfx_off:shown), and the graphics back by the re-check on
//             a load (back_auto) or after a tap (back_tap), each once
//   app       the iPhone app's page: the 3D view is handed app beside kiosk,
//             and is no wall there; a wall's host hands kiosk alone
//
// usage: live_aboard_card.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, loaded: [...], failures: [...] }

import * as nodeModule from "node:module";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, rafQueue } from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_card.mjs <www/padspan-ha dir>"); process.exit(2); }
// Every module node loads from here on, by URL (the card's dynamic imports
// included). registerHooks runs the hook in this thread, synchronously.
const loaded = [];
if (typeof nodeModule.registerHooks !== "function") {
  console.log(JSON.stringify({ cases: {}, loaded: [], failures: [{ name: "harness", detail: `node ${process.version} has no module.registerHooks (22.15+ / 23.5+)` }] }));
  process.exit(1);
}
// A download that fails (heal): while a case sets failLoad, every module whose address it matches.
let failLoad = null;
nodeModule.registerHooks({ load(url, context, nextLoad) {
  loaded.push(url);
  if (failLoad && failLoad.test(url)) throw new Error(`net::ERR_FAILED ${url}`);
  return nextLoad(url, context);
} });
install(globalThis);
// The session's storage, as a browser has it (the shim has localStorage only).
globalThis.sessionStorage = {
  _d: {}, getItem(k) { return this._d[k] ?? null; }, setItem(k, v) { this._d[k] = String(v); },
  removeItem(k) { delete this._d[k]; }, clear() { this._d = {}; },
};
// Every listener, timer, frame and observer anything asks for, counted as it
// is asked for: absent, off and below Pro must build the card with exactly
// the same ones (a listener or a timer leaves nothing in the markup).
const asked = {};
const counted = (key, fn) => function(...a){ const k = typeof a[0] === "string" ? `${key}:${a[0]}` : key; asked[k] = (asked[k] || 0) + 1; return fn.apply(this, a); };
globalThis.Node.prototype.addEventListener = counted("listen", globalThis.Node.prototype.addEventListener);
globalThis.addEventListener = counted("window", globalThis.addEventListener);
document.addEventListener = counted("document", document.addEventListener);
for (const k of ["setTimeout", "setInterval", "requestAnimationFrame", "queueMicrotask"]) if (typeof globalThis[k] === "function") globalThis[k] = counted(k, globalThis[k]);
for (const k of ["ResizeObserver", "IntersectionObserver", "MutationObserver"]) {
  const C = globalThis[k];
  globalThis[k] = class extends C { constructor(...a){ super(...a); asked[k] = (asked[k] || 0) + 1; } };
}
/** What building with `fn` asked for: {listen:click: 3, setTimeout: 1, ...}. */
function askedBy(fn){
  const before = { ...asked };
  const r = fn();
  const d = {};
  for (const [k, v] of Object.entries(asked)) if (v !== (before[k] || 0)) d[k] = v - (before[k] || 0);
  return { r, d: JSON.stringify(Object.keys(d).sort().map(k => [k, d[k]])) };
}

const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; } };
const sleep = (ms) => new Promise(r => globalThis._realSetTimeout(r, ms));
// Everything the 3D house brings: its modules (every views/live_aboard*.js:
// the view, the house, its use surface, the editor and its rules, rain and
// snow, the Showcase look, Furnish, its rules and the builders, furniture
// that is a device), the compass, three.js.
const threeLoads = () => loaded.filter(u => /\/views\/(live_aboard(_[a-z0-9]+)?|fabric_compass)\.js|\/vendor\/three\//.test(u));

// ── a small two-storey house with lights ───────────────────────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "up", name: "Upstairs", level: 1 }],
  floor_elevations: { main: 0, up: 2.8 },
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Hall: rect("main", 6.1, 0, 10, 4), Loft: rect("up", 0, 0, 5, 5) },
  light_positions_m: {
    "light.kitchen_pots": { x_m: 3, y_m: 2, floor_id: "main", width_cm: 200, height_cm: 120 },
    "light.hall_pendant": { x_m: 8, y_m: 2, floor_id: "main" },
    "light.loft_strip": { x_m: 2, y_m: 0.3, floor_id: "up", width_cm: 300, height_cm: 5, rotation: 30 },
  },
  rf_barriers_m: [{ id: "bar_1", name: "Front window", material: "glass", floor_id: "main", points_m: [[1, 0], [3, 0]] }],
};
const FLOORS = MODEL.floors;
const STATES = {
  "light.kitchen_pots": { state: "on", attributes: { friendly_name: "Kitchen pots", brightness: 200, rgb_color: [255, 180, 90] } },
  "light.hall_pendant": { state: "off", attributes: { friendly_name: "Hall pendant" } },
  "light.loft_strip": { state: "on", attributes: { friendly_name: "Loft strip", brightness: 120 } },
};
const LIGHTS = LM.gatherLights(STATES, {}, {}, "pro", {}, {}, {}, {}, 1_700_000_000_000);
const LBE = Object.fromEntries(LIGHTS.map(l => [l.entity_id, l]));

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const sent = [];
// Every read and write of the 3D file the hosts hand over (house3d_get, house3d_edit).
const fileCalls = [];
const H3 = (enabled, slot = "atlas", extra = {}) => ({ slot, settings: { atlas_3d_enabled: enabled, atlas_3d_quality: "auto", ...extra },
  telemetry: (n) => sent.push(n),
  load: () => { fileCalls.push(`load:${slot}`); return Promise.resolve({ data: {} }); },
  edit: (c) => { fileCalls.push(`edit:${slot}`); return Promise.resolve({ data: c }); } });
// Mapping → Furnish's host (P2): the 3D view forced, the Furnish tool's own bits.
const H3F = (enabled) => ({ ...H3(enabled, "builder"), furnish: true, callWS: async () => ({}), toast: () => {}, entities: {} });
function card({ house3d, layoutV2 = false, display = false, tier = "pro", M = LM, more = {} } = {}) {
  const view = { floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 };
  const host = { el, view, floors: FLOORS, model: MODEL, byRoom: {}, hiddenEids: new Set(), lightsByEid: LBE, lightsLoading: false,
    tier, layoutV2, displayMode: display, saveView: async () => {}, onHexesBuilt() {}, ...more };
  if (house3d !== undefined) host.house3d = house3d;
  const c = M.buildLightsMapCard(host);
  const stage = c._all().find(n => n.classList && n.classList.contains("lv-stage"));
  return { c, stage, svg: stage && stage.innerHTML };
}
// The whole card as text: tags, classes, attributes, inline styles, text,
// markup, form state — everything the shim keeps of what was built.
function ser(n, skip) {
  if (!n) return "";
  if (skip && skip(n)) return "";
  if (n.localName === "#text") return JSON.stringify(n.textContent);
  const attrs = Object.entries(n.attributes || {}).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" ");
  return `<${n.localName} .class=${JSON.stringify(n.className)} ${attrs} .style=${JSON.stringify(n.style.cssText)}`
    + ` .html=${JSON.stringify(n._html || "")} .text=${JSON.stringify(n._text || "")} .v=${JSON.stringify([n._value, !!n.checked, !!n.disabled])}>`
    + n.children.map(c => ser(c, skip)).join("") + `</${n.localName}>`;
}
const isSwitch = (n) => !!(n.attributes && "data-la3d-switch" in n.attributes);
const switchesIn = (c) => c._all().filter(isSwitch);
const PICK = (slot) => `padspan_lv_3d_${slot}`;

// ── off: nothing changes, nothing loads, nothing is sent ─────────────────────
await tryCase("off: absent and off are byte-identical; on but Map changes only the switch", async () => {
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(PICK("builder"));
  const out = {};
  for (const [name, layout] of Object.entries({ classic: {}, v2: { layoutV2: true }, display: { layoutV2: true, display: true } })) {
    const A = askedBy(() => card(layout)), O = askedBy(() => card({ ...layout, house3d: H3(false) }));
    const U = askedBy(() => card({ ...layout, house3d: { slot: "atlas", settings: {}, telemetry: (n) => sent.push(n) } }));
    const N = askedBy(() => card({ ...layout, house3d: null }));
    const FO = askedBy(() => card({ ...layout, house3d: H3F(false) }));      // Mapping → Furnish's host, the switch off
    const absent = A.r, off = O.r, unset = U.r, nul = N.r;
    const onMap = card({ ...layout, house3d: H3(true) });
    localStorage.setItem(PICK("builder"), "0");
    const onMapBuilder = card({ ...layout, house3d: H3(true, "builder") });
    const a = ser(absent.c);
    out[name] = {
      absentIsOff: a === ser(off.c) && a === ser(unset.c) && a === ser(nul.c) && a === ser(FO.r.c),
      // ...and asks for the same listeners, timers, frames and observers.
      sameAsks: A.d.length > 2 && O.d === A.d && U.d === A.d && N.d === A.d && FO.d === A.d,
      svgSame: absent.svg.length > 1000 && [off, unset, nul, onMap, onMapBuilder].every(x => x.svg === absent.svg),
      onlySwitch: ser(onMap.c, isSwitch) === a && ser(onMapBuilder.c, isSwitch) === a,
      switchShown: switchesIn(onMap.c).length >= 1 && switchesIn(off.c).length === 0,
      stageShown: onMap.stage.style.display !== "none",
    };
  }
  check("off: absent and off are byte-identical; on but Map changes only the switch",
    Object.values(out).every(o => Object.values(o).every(Boolean)), out);
});
// P6: a beacon's look (a tag made in Furnish) is drawn on the flat Atlas only
// inside Show beacons. With it off, beacons that have looks change nothing at
// all; on, a beacon with no look is the very same dot as before.
await tryCase("off: a beacon's look shows only inside Show beacons", async () => {
  const B = (look) => [{ key: "ble:keys", label: "Keys", x_m: 2, y_m: 2, floor_id: "main", ...(look ? { look } : {}) }];
  const LOOK = { form: "fob", color: "#ff0000", accent: "#00ff00" };
  const absent = card();
  const offLooks = card({ more: { showBeacons: false, beacons: B(LOOK) } });
  const offLooks3d = card({ house3d: H3(true), more: { showBeacons: false, beacons: B(LOOK) } });
  const onPlain = card({ more: { showBeacons: true, beacons: B(null) } });
  const onLook = card({ more: { showBeacons: true, beacons: B(LOOK) } });
  // The plain dot as the Atlas draws it round its own spot, at its size on the screen (iso_lights.js beaconLayerSVG).
  const dot = 'r="6" fill="#5eead4"';
  check("off: a beacon's look shows only inside Show beacons",
    ser(offLooks.c) === ser(absent.c) && ser(offLooks3d.c, isSwitch) === ser(absent.c) && offLooks.svg === absent.svg
    && onPlain.svg.includes(dot) && !absent.svg.includes(dot) && !onLook.svg.includes(dot)
    && onLook.svg.includes('fill="#ff0000"') && onLook.svg.includes('fill="#00ff00"') && onLook.svg.includes(">Keys<"),
    { plainDot: onPlain.svg.includes(dot), lookDot: onLook.svg.includes(dot) });
});
// P8: Rain and snow and the Showcase look switched on, with the flat map
// raining (its own overlay) and in a Showcase theme: off, or on but showing
// Map, the card is still exactly what it was, and nothing of Live Aboard loads.
await tryCase("off: Rain and snow and the Showcase look change nothing while off or showing Map", async () => {
  localStorage.removeItem(PICK("atlas"));
  const more = { showcase: true, showcaseTheme: "neo_hud",
    weather: { slot: "atlas", settings: { atlas_weather_enabled: true }, entities: {}, telemetry: () => {},
               states: { "weather.home": { entity_id: "weather.home", state: "pouring", attributes: { temperature: 9 } } } } };
  const extra = { atlas_3d_weather: true, atlas_3d_showcase: true };
  // The flat map's weather overlay is one element moved into the newest card,
  // its animations anchored to the clock: each card is checked for it as it
  // is built, and compared without it.
  const isWx = (n) => !!(n.classList && n.classList.contains("lv-wx"));
  const hasWx = (c) => c._all().some(isWx);
  const absent = card({ more }), wxA = hasWx(absent.c), a = ser(absent.c, isWx);
  const off = card({ more, house3d: H3(false, "atlas", extra) }), wxO = hasWx(off.c), o = ser(off.c, isWx);
  const onMap = card({ more, house3d: H3(true, "atlas", extra) }), wxM = hasWx(onMap.c), m = ser(onMap.c, (n) => isSwitch(n) || isWx(n));
  check("off: Rain and snow and the Showcase look change nothing while off or showing Map",
    wxA && wxO && wxM && a === o && m === a && absent.svg.length > 1000 && off.svg === absent.svg && onMap.svg === absent.svg
    && onMap.stage.style.display !== "none" && threeLoads().length === 0 && sent.length === 0 && fileCalls.length === 0,
    { overlay: [wxA, wxO, wxM], same: [a === o, m === a], loaded: threeLoads().length, sent: sent.length, files: fileCalls.length });
});
// One look (atlas_3d_look): the Atlas's look or Live Aboard's own, in a
// Showcase theme or the plain Atlas: off, or on but showing Map, the card is
// exactly what it was, and nothing of Live Aboard loads.
await tryCase("off: the look choice changes nothing while off or showing Map", async () => {
  localStorage.removeItem(PICK("atlas"));
  const out = [];
  for (const more of [{ showcase: true, showcaseTheme: "hygge" }, { showcase: false, showcaseTheme: "hygge" }]) {
    const absent = card({ more }), a = ser(absent.c);
    for (const look of ["atlas", "own", undefined]) {
      const extra = look === undefined ? {} : { atlas_3d_look: look };
      const off = card({ more, house3d: H3(false, "atlas", extra) });
      const onMap = card({ more, house3d: H3(true, "atlas", extra) });
      out.push({ look, show: more.showcase, off: ser(off.c) === a && off.svg === absent.svg,
                 map: ser(onMap.c, isSwitch) === a && onMap.svg === absent.svg });
    }
  }
  check("off: the look choice changes nothing while off or showing Map",
    out.every(o => o.off && o.map) && threeLoads().length === 0 && sent.length === 0 && fileCalls.length === 0,
    { out, loaded: threeLoads().length, sent: sent.length, files: fileCalls.length });
});
// P6: Show people and Show tags & scanners switched on, with a snapshot to
// read: off, or on but showing Map, the card is exactly what it was, nothing
// of Live Aboard loads and the snapshot is never read.
await tryCase("off: Show people and Show tags & scanners change nothing while off or showing Map; nothing is read", async () => {
  localStorage.removeItem(PICK("atlas"));
  let reads = 0;
  const people = { read: () => { reads++; return Promise.resolve({ objects: { list: [] } }); }, everyMs: 5000, snapshot: () => { reads++; return null; } };
  const extra = { atlas_3d_people: true, atlas_3d_tags: true };
  const absent = card({}), a = ser(absent.c);
  const off = card({ house3d: { ...H3(false, "atlas", extra), people } }), o = ser(off.c);
  const onMap = card({ house3d: { ...H3(true, "atlas", extra), people } }), m = ser(onMap.c, isSwitch);
  await new Promise(r => globalThis._realSetTimeout(r, 0));
  check("off: Show people and Show tags & scanners change nothing while off or showing Map; nothing is read",
    a === o && m === a && off.svg === absent.svg && onMap.svg === absent.svg && threeLoads().length === 0 && sent.length === 0
    && fileCalls.length === 0 && reads === 0, { same: [a === o, m === a], loaded: threeLoads().length, reads, files: fileCalls.length });
});
await tryCase("gate: on but below Pro (free, bright) is exactly off, even with 3D picked", async () => {
  localStorage.setItem(PICK("atlas"), "1"); localStorage.setItem(PICK("builder"), "1");
  const out = {};
  for (const tier of ["free", "bright"]) {
    for (const [name, layout] of Object.entries({ classic: {}, v2: { layoutV2: true }, display: { layoutV2: true, display: true } })) {
      const A = askedBy(() => card({ ...layout, tier })), On = askedBy(() => card({ ...layout, tier, house3d: H3(true) }));
      const OnB = askedBy(() => card({ ...layout, tier, house3d: H3(true, "builder") })), Off = askedBy(() => card({ ...layout, tier, house3d: H3(false) }));
      const OnF = askedBy(() => card({ ...layout, tier, house3d: H3F(true) }));
      const absent = A.r, on = On.r, onB = OnB.r, off = Off.r;
      const a = ser(absent.c);
      out[`${tier}/${name}`] = { same: a === ser(on.c) && a === ser(onB.c) && a === ser(off.c) && a === ser(OnF.r.c),
        sameAsks: A.d.length > 2 && On.d === A.d && OnB.d === A.d && Off.d === A.d && OnF.d === A.d,
        noSwitch: switchesIn(on.c).length === 0 && switchesIn(onB.c).length === 0 && switchesIn(OnF.r.c).length === 0,
        flat: on.stage.style.display !== "none" && !on.c._all().some(n => n.classList && n.classList.contains("la3d")) };
    }
  }
  await sleep(30);
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(PICK("builder"));
  check("gate: on but below Pro (free, bright) is exactly off, even with 3D picked",
    Object.values(out).every(o => Object.values(o).every(Boolean)) && threeLoads().length === 0 && sent.length === 0
    && fileCalls.length === 0, { out, loaded: threeLoads(), sent, fileCalls });
});
await tryCase("gate: on at Pro shows the switch, on both screens", async () => {
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(PICK("builder"));
  const a = card({ tier: "pro", house3d: H3(true, "atlas") }), b = card({ tier: "pro", house3d: H3(true, "builder") });
  const d = card({ tier: "pro", layoutV2: true, display: true, house3d: H3(true, "atlas") });
  check("gate: on at Pro shows the switch, on both screens", switchesIn(a.c).length === 1 && switchesIn(b.c).length === 1
    && switchesIn(d.c).length === 2 && threeLoads().length === 0, { a: switchesIn(a.c).length, b: switchesIn(b.c).length, d: switchesIn(d.c).length });
});
await tryCase("noImport: off never loads the 3D module or three.js", async () => {
  await sleep(50);
  check("noImport: off never loads the 3D module or three.js", threeLoads().length === 0
    && loaded.some(u => /\/views\/lights_map\.js/.test(u)), threeLoads());
});
await tryCase("file: off, below Pro, or on but Map: the 3D file is never read or written", async () => {
  await sleep(30);
  check("file: off, below Pro, or on but Map: the 3D file is never read or written", fileCalls.length === 0, fileCalls);
});
await tryCase("silent: nothing is sent while the feature is off, or on but showing Map", async () => {
  await sleep(20);
  check("silent: nothing is sent while the feature is off, or on but showing Map", sent.length === 0, sent);
});

// ── the switch ──────────────────────────────────────────────────────────────
await tryCase("switch: beside the zoom buttons, and in the rail on the edge-to-edge layout", async () => {
  localStorage.removeItem(PICK("atlas"));
  const classic = card({ house3d: H3(true) }), display = card({ layoutV2: true, display: true, house3d: H3(true) });
  const zoom = (c) => c._all().find(n => n.className === "lv-zoomseg" && !isSwitch(n));
  const seg = (c) => c._all().find(n => isSwitch(n) && n.classList.contains("lv-zoomseg"));
  const z = zoom(classic.c), s = seg(classic.c);
  const nextToZoom = z && s && z.parentNode === s.parentNode && s.parentNode.children.indexOf(s) === s.parentNode.children.indexOf(z) + 1;
  const buttons = s ? s.children.filter(b => b.localName === "button").map(b => [b.textContent, b.getAttribute("aria-pressed")]) : [];
  const rail = display.c._all().find(n => n.classList && n.classList.contains("lv-rail"));
  const railBtn = rail && rail.children.find(isSwitch);
  const hideBtn = rail && rail.children[rail.children.length - 1];
  check("switch: beside the zoom buttons, and in the rail on the edge-to-edge layout",
    nextToZoom && JSON.stringify(buttons) === JSON.stringify([["Map", "true"], ["Live Aboard", "false"]])
    && railBtn && railBtn.classList.contains("lv-railbtn") && !railBtn.classList.contains("on") && railBtn !== hideBtn
    && !!seg(display.c), { nextToZoom, buttons, rail: !!railBtn });
});
await tryCase("pick: each screen remembers Map or 3D, per browser", async () => {
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(PICK("builder"));
  // Off in this process for the pick itself: no WebGL, and nothing loads
  // until a 3D view is wanted — so the click is checked by what it stores.
  const a = card({ house3d: H3(true, "atlas") });
  const seg = a.c._all().find(n => isSwitch(n) && n.classList.contains("lv-zoomseg"));
  const btn3d = seg.children.find(b => b.textContent === "Live Aboard"), btnMap = seg.children.find(b => b.textContent === "Map");
  btnMap.click();
  const afterMap = localStorage.getItem(PICK("atlas"));
  const b = card({ house3d: H3(true, "builder") });
  const builderStill = localStorage.getItem(PICK("builder"));
  const mapPressed = b.c._all().find(n => isSwitch(n) && n.classList.contains("lv-zoomseg")).children.find(x => x.textContent === "Map").getAttribute("aria-pressed");
  check("pick: each screen remembers Map or 3D, per browser", afterMap === "0" && builderStill === null && mapPressed === "true"
    && btn3d && threeLoads().length === 0, { afterMap, builderStill, mapPressed });
});

// ── fallback: on and 3D, in a place with no WebGL ───────────────────────────
const NodeCls = globalThis.Node;
const realGetContext = NodeCls.prototype.getContext;
async function waitFor(fn, ms = 8000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (fn()) return true; await sleep(20); }
  return false;
}
// A fresh copy of the card's module, as a reload gives (its own 3D state; the
// query is its build, as the panel's cache-busting query is).
const reload = (build) => import(pathToFileURL(join(WWW, "views", "lights_map.js")).href + build);
const FAILED = "padspan_la3d_failed";
const loadsOf = (build) => loaded.filter(u => u.endsWith("/views/live_aboard.js" + build) || u.includes("/vendor/three/three.module.min.js" + build));
const glNone = function (kind, ...a) { return /webgl/i.test(String(kind)) ? null : realGetContext.call(this, kind, ...a); };
const glThrows = function (kind, ...a) {
  return /webgl/i.test(String(kind)) ? new Proxy({}, { get: () => () => undefined }) : realGetContext.call(this, kind, ...a);
};
const why3d = (c) => { const w = c._all().find(n => n.attributes && "data-la3d-why" in n.attributes); return w && w.style.display !== "none" ? w.textContent : ""; };
const seg3d = (c) => c._all().find(n => isSwitch(n) && n.classList.contains("lv-zoomseg")).children.find(b => b.textContent === "Live Aboard");
await tryCase("fallback: no WebGL keeps the flat Atlas, downloads nothing, is counted once and says why", async () => {
  NodeCls.prototype.getContext = glNone;
  sent.length = 0;
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(FAILED);
  const M = await reload("?page=nogl");
  const one = card({ house3d: H3(true, "atlas"), M });
  seg3d(one.c).click();
  const stored = localStorage.getItem(PICK("atlas"));
  const counted = await waitFor(() => sent.includes("house3d_fallback:no_webgl"), 500);
  // The next poll's card: the stored pick is 3D; this screen cannot.
  const two = card({ house3d: H3(true, "atlas"), M });
  await sleep(30);
  const b3 = seg3d(two.c), kept = JSON.parse(localStorage.getItem(FAILED) || "null");
  const flat = [one, two].every(x => x.stage.style.display !== "none" && !x.c._all().some(n => n.classList && n.classList.contains("la3d")));
  check("fallback: no WebGL keeps the flat Atlas, downloads nothing, is counted once and says why", stored === "1" && counted && flat
    && loadsOf("?page=nogl").length === 0 && JSON.stringify(sent) === JSON.stringify(["house3d_fallback:no_webgl"])
    && b3.getAttribute("aria-disabled") === "true" && !b3.disabled && /WebGL/.test(b3.getAttribute("title") || "") && /WebGL/.test(why3d(two.c))
    && kept && kept.build === "?page=nogl" && kept.why === "no_webgl",
    { stored, counted, flat, loads: loadsOf("?page=nogl"), sent: [...sent], why: why3d(two.c), kept });
});
await tryCase("fallback: a screen too slow in this session stays flat on a reload: nothing loaded or sent, and it says why", async () => {
  NodeCls.prototype.getContext = glThrows;               // WebGL there: only the memory keeps it flat
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1");
  sessionStorage.setItem(FAILED, JSON.stringify({ build: "?page=slow", why: "slow_gpu" }));
  const M = await reload("?page=slow");
  const a = card({ house3d: H3(true, "atlas"), M }), d = card({ house3d: H3(true, "atlas"), M, layoutV2: true, display: true });
  await sleep(60);
  // On the edge-to-edge layout a tap on the greyed rail button opens the
  // drawer where the switch says why.
  const rail = d.c._all().find(n => isSwitch(n) && n.classList.contains("lv-railbtn"));
  rail.click();
  const drawer = d.c._all().find(n => n.classList && n.classList.contains("lv-drawer") && n.classList.contains("open"));
  check("fallback: a screen too slow in this session stays flat on a reload: nothing loaded or sent, and it says why",
    loadsOf("?page=slow").length === 0 && sent.length === 0 && /too slow/.test(why3d(a.c)) && seg3d(a.c).getAttribute("aria-disabled") === "true"
    && a.stage.style.display !== "none" && rail.getAttribute("aria-disabled") === "true" && !rail.disabled && !!drawer && /too slow/.test(why3d(drawer)),
    { loads: loadsOf("?page=slow"), sent: [...sent], why: why3d(a.c), drawer: !!drawer });
});
await tryCase("fallback: a new build tries again", async () => {
  NodeCls.prototype.getContext = glThrows;
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1");
  sessionStorage.setItem(FAILED, JSON.stringify({ build: "?page=slow", why: "slow_gpu" }));
  const M = await reload("?page=newer");
  card({ house3d: H3(true, "atlas"), M });
  const tried = await waitFor(() => loadsOf("?page=newer").length === 2);
  const counted = await waitFor(() => sent.includes("house3d_fallback:error"));
  check("fallback: a new build tries again", tried && counted, { loads: loadsOf("?page=newer"), sent: [...sent] });
});
await tryCase("fallback: too slow is for the session only: one kept for the browser, as an older build kept it, is tried again", async () => {
  NodeCls.prototype.getContext = glThrows;
  sent.length = 0;
  sessionStorage.removeItem(FAILED);
  localStorage.setItem(PICK("atlas"), "1");
  localStorage.setItem(FAILED, JSON.stringify({ build: "?page=kept", why: "slow_gpu" }));
  const M = await reload("?page=kept");
  card({ house3d: H3(true, "atlas"), M });
  const tried = await waitFor(() => loadsOf("?page=kept").length === 2);
  const counted = await waitFor(() => sent.includes("house3d_fallback:error"));
  check("fallback: too slow is for the session only: one kept for the browser, as an older build kept it, is tried again",
    tried && counted, { loads: loadsOf("?page=kept"), sent: [...sent] });
  localStorage.removeItem(FAILED);
});

// ── retry: a tap on the greyed 3D button, or on the reason, tries once more ──
// A GL that works (stub_gl.mjs: it answers three.js and draws nothing), kept
// aside until a case wants it.
const glWorks = (() => {
  const keep = NodeCls.prototype.getContext;
  installStubGL();
  const g = NodeCls.prototype.getContext;
  NodeCls.prototype.getContext = keep;
  return g;
})();
const whyOf = (c) => c._all().find(n => n.attributes && "data-la3d-why" in n.attributes);
await tryCase("retry: a tap on the greyed 3D button tries once more; no WebGL still, the reason is back, counted once", async () => {
  let looks = 0;                                         // each time WebGL2 is asked for
  NodeCls.prototype.getContext = function (kind, ...a) {
    if (/webgl/i.test(String(kind))) { looks++; return null; }
    return realGetContext.call(this, kind, ...a);
  };
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const M = await reload("?page=retry1");
  card({ house3d: H3(true, "atlas"), M });               // no WebGL: remembered
  const two = card({ house3d: H3(true, "atlas"), M });   // the next poll: greyed, and why
  const before = { looks, why: why3d(two.c) };
  seg3d(two.c).click();
  const after = { looks, why: why3d(two.c), off: seg3d(two.c).getAttribute("aria-disabled"), kept: JSON.parse(localStorage.getItem(FAILED) || "null") };
  // Edge to edge: a tap on the greyed rail button opens the drawer where the
  // switch says why; tapped again, it tries once more.
  const d = card({ house3d: H3(true, "atlas"), M, layoutV2: true, display: true });
  const rail = d.c._all().find(n => isSwitch(n) && n.classList.contains("lv-railbtn"));
  rail.click();
  const opened = { looks, drawer: !!d.c._all().find(n => n.classList && n.classList.contains("lv-drawer") && n.classList.contains("open")) };
  rail.click();
  const again = { looks, off: rail.getAttribute("aria-disabled") };
  await sleep(30);
  check("retry: a tap on the greyed 3D button tries once more; no WebGL still, the reason is back, counted once",
    /WebGL/.test(before.why) && after.looks === before.looks + 1 && /WebGL/.test(after.why) && after.off === "true"
    && after.kept && after.kept.why === "no_webgl" && opened.drawer && opened.looks === after.looks
    && again.looks === after.looks + 1 && again.off === "true"
    && JSON.stringify(sent) === JSON.stringify(["house3d_fallback:no_webgl"]) && loadsOf("?page=retry1").length === 0,
    { before, after, opened, again, sent: [...sent], loads: loadsOf("?page=retry1") });
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(FAILED);
});
await tryCase("retry: a tap on the reason tries once more; able now, the 3D view shows", async () => {
  NodeCls.prototype.getContext = glWorks;
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED);
  sessionStorage.setItem(FAILED, JSON.stringify({ build: "?page=retry2", why: "slow_gpu" }));
  const M = await reload("?page=retry2");
  const one = card({ house3d: H3(true, "atlas"), M });   // too slow in this session: flat, and why
  await sleep(30);
  const before = { why: why3d(one.c), loads: loadsOf("?page=retry2").length };
  whyOf(one.c).click();
  const shown = await waitFor(() => loadsOf("?page=retry2").length === 2 && one.stage.style.display === "none"
    && one.c._all().some(n => n.classList && n.classList.contains("la3d")));
  const after = { why: why3d(one.c), lit: seg3d(one.c).getAttribute("aria-pressed"), session: sessionStorage.getItem(FAILED) };
  check("retry: a tap on the reason tries once more; able now, the 3D view shows",
    /too slow/.test(before.why) && before.loads === 0 && shown && after.why === "" && after.lit === "true" && after.session === null
    && !sent.some(n => n.startsWith("house3d_fallback")), { before, shown, after, sent: [...sent] });
  one.c._all().find(n => isSwitch(n) && n.classList.contains("lv-zoomseg")).children.find(b => b.textContent === "Map").click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas"));
});
// ── heal: what time can mend comes back by itself on a later poll ─────────────
const realNow = Date.now;
/** A card built `ms` after `t0` (the card's own clock: Date.now), as that poll's. */
const cardAt = (t0, ms, opts) => { Date.now = () => t0 + ms; try { return card(opts); } finally { Date.now = realNow; } };
const mapBtn = (c) => c._all().find(n => isSwitch(n) && n.classList.contains("lv-zoomseg")).children.find(b => b.textContent === "Map");
const shows3d = (x) => x.stage.style.display === "none" && x.c._all().some(n => n.classList && n.classList.contains("la3d"));
await tryCase("heal: a code download that failed is asked for again by itself under &retry=n, a few times, waiting longer each time", async () => {
  NodeCls.prototype.getContext = glWorks;
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const build = "?page=heal1", M = await reload(build), t0 = realNow();
  const tries = () => loaded.filter(u => u.includes("/views/live_aboard.js" + build)).map(u => u.split("/views/live_aboard.js")[1]);
  failLoad = /\/views\/live_aboard\.js\?page=heal1(&retry=[12])?$/;     // the first three downloads fail
  try {
    const one = cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
    const counted = await waitFor(() => sent.includes("house3d_fallback:load"));
    await sleep(20);
    const at = {};
    for (const s of [1, 29, 31, 60, 91, 205, 211, 400, 10000]) {
      const x = cardAt(t0, s * 1000, { house3d: H3(true, "atlas"), M });
      await sleep(60);                                   // a download that fails, fails at once here
      if (s === 211) await waitFor(() => shows3d(x));    // the fourth, which works: the view on this poll's card
      at[s] = tries().slice();
    }
    const last = cardAt(t0, 10001 * 1000, { house3d: H3(true, "atlas"), M });
    const shown = await waitFor(() => shows3d(last));
    check("heal: a code download that failed is asked for again by itself under &retry=n, a few times, waiting longer each time",
      counted && one.stage.style.display !== "none"
      && JSON.stringify(at[29]) === JSON.stringify([build]) && JSON.stringify(at[31]) === JSON.stringify([build, `${build}&retry=1`])
      && at[60].length === 2 && at[91].length === 3 && at[205].length === 3 && at[211].length === 4 && at[10000].length === 4
      && at[211][3] === `${build}&retry=3` && shown
      // The download that never arrived is load (error is the view's own guard), once; each try is counted, and how it went.
      && JSON.stringify(sent.filter(n => n.startsWith("house3d_fallback:"))) === JSON.stringify(["house3d_fallback:load"])
      && JSON.stringify(sent.filter(n => n.startsWith("house3d_retry:"))) === JSON.stringify(
        ["house3d_retry:load:fail", "house3d_retry:load:fail", "house3d_retry:load:ok"]),
      { counted, at, shown, sent: [...sent] });
    mapBtn(last.c).click();
  } finally {
    failLoad = null;
    NodeCls.prototype.getContext = realGetContext;
    localStorage.removeItem(PICK("atlas"));
  }
});
await tryCase("heal: a download asked for again keeps the panel's language", async () => {
  NodeCls.prototype.getContext = glWorks;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const build = "?page=heal2", M = await reload(build), t0 = realNow();
  const I18N = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href + build);
  const asked = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (u) => { asked.push(String(u)); return { ok: true, json: async () => ({ "Live Aboard": "Live an Bord" }) }; };
  failLoad = /\/views\/live_aboard\.js\?page=heal2$/;
  try {
    await I18N.useLanguage({ language: "de" }, ["aboard"]);
    cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
    await waitFor(() => loaded.some(u => u.endsWith("/views/live_aboard.js" + build)));
    await sleep(30);
    cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
    const x = cardAt(t0, 31000, { house3d: H3(true, "atlas"), M });
    const shown = await waitFor(() => shows3d(x));
    // Every file evaluated under the retry's address (each address is one copy, evaluated once): the 3D view's own
    // only. The panel's (its words, the Atlas's code, the dialogs' keys and the rest) keep their one copy, so the
    // view speaks the panel's language and nothing listens or ticks twice (the review's B1).
    const root = pathToFileURL(join(WWW, "x")).href.slice(0, -1);
    const again = loaded.filter(u => u.includes(build + "&retry=1")).map(u => u.slice(root.length).split("?")[0]);
    const panels = ["views/lights_map.js", "views/i18n.js", "views/dialog_keys.js", "views/iso_lights.js", "views/atlas_screen.js",
      "views/atlas_weather.js", "views/scene_row.js", "views/editions.js", "views/ui_error.js", "views/iso_motion.js", "first_open.js"];
    check("heal: a download asked for again keeps the panel's language",
      shown && again.includes("views/live_aboard.js") && again.includes("views/live_aboard_house.js")
      && again.includes("vendor/three/three.module.min.js") && !again.some(f => panels.includes(f))
      && again.every(f => /^(vendor\/three\/|views\/(live_aboard(_[a-z]+)?|atlas_heights|fabric_compass|figure_body|people_trails|person_home|view_tone|unsaved_work)\.js$)/.test(f))
      && I18N.currentLanguage() === "de" && !asked.some(u => u.includes("&retry=")), { shown, again, asked });
    mapBtn(x.c).click();
  } finally {
    failLoad = null;
    globalThis.fetch = realFetch;
    await I18N.useLanguage({ language: "en" }, []);
    NodeCls.prototype.getContext = realGetContext;
    localStorage.removeItem(PICK("atlas"));
  }
});
await tryCase("heal: a panel file that failed is asked for again under the 3D view's own address, so a retry heals it", async () => {
  // The review's C2: a retry asks for the panel's files under the page's stamp, so one of those that failed stayed
  // failed, and the 3D view that needs it never came back. Each the page may not hold yet is asked for again under
  // the 3D file's own address (its &retry=n) when the page's failed: the only copy then.
  NodeCls.prototype.getContext = glWorks;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const build = "?page=heal6";
  const healed = ["i18n", "atlas_screen", "iso_motion", "room_spot", "door_types", "outdoor_space"];
  failLoad = new RegExp(`/views/(${healed.join("|")})\\.js\\?page=heal6$`);   // the page's address of each, for good
  try {
    const M = await reload(build), t0 = realNow();
    cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
    await waitFor(() => loaded.some(u => u.endsWith("/views/live_aboard.js" + build)));
    await sleep(30);
    cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
    const x = cardAt(t0, 31000, { house3d: H3(true, "atlas"), M });
    const shown = await waitFor(() => shows3d(x));
    const root = pathToFileURL(join(WWW, "x")).href.slice(0, -1);
    const again = loaded.filter(u => u.includes(build + "&retry=1")).map(u => u.slice(root.length).split("?")[0]);
    check("heal: a panel file that failed is asked for again under the 3D view's own address, so a retry heals it",
      shown && healed.every(f => again.includes(`views/${f}.js`))
      // The panel's files that loaded keep their one copy.
      && !again.some(f => ["views/lights_map.js", "views/dialog_keys.js", "views/iso_lights.js", "views/light_codes.js",
        "views/editions.js", "views/ui_error.js"].includes(f)), { shown, again });
    mapBtn(x.c).click();
  } finally {
    failLoad = null;
    NodeCls.prototype.getContext = realGetContext;
    localStorage.removeItem(PICK("atlas"));
  }
});
await tryCase("heal: a panel file healed asks for the panel's other files under the page's stamp, so it keeps the panel's language", async () => {
  // The re-review's B2: atlas_screen.js healed (asked for again under &retry=n, its page copy failed) passed that
  // address on, so it ran a second i18n.js of its own that never got the panel's language. It asks for the panel's
  // files as a 3D file does now: under the page's stamp, under its own address only if that failed.
  NodeCls.prototype.getContext = glWorks;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const build = "?page=heal7";
  const I18N = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href + build);
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ "Live Aboard": "Live an Bord" }) });
  failLoad = /\/views\/atlas_screen\.js\?page=heal7$/;
  try {
    await I18N.useLanguage({ language: "de" }, ["aboard"]);
    const M = await reload(build), t0 = realNow();
    cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
    await waitFor(() => loaded.some(u => u.endsWith("/views/live_aboard.js" + build)));
    await sleep(30);
    cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
    const x = cardAt(t0, 31000, { house3d: H3(true, "atlas"), M });
    const shown = await waitFor(() => shows3d(x));
    const root = pathToFileURL(join(WWW, "x")).href.slice(0, -1);
    const again = loaded.filter(u => u.includes(build + "&retry=1")).map(u => u.slice(root.length).split("?")[0]);
    check("heal: a panel file healed asks for the panel's other files under the page's stamp, so it keeps the panel's language",
      shown && again.includes("views/atlas_screen.js") && !again.includes("views/i18n.js") && I18N.currentLanguage() === "de",
      { shown, again, language: I18N.currentLanguage() });
    mapBtn(x.c).click();
  } finally {
    failLoad = null;
    globalThis.fetch = realFetch;
    await I18N.useLanguage({ language: "en" }, []);
    NodeCls.prototype.getContext = realGetContext;
    localStorage.removeItem(PICK("atlas"));
  }
});
await tryCase("heal: a lost context waits; never given back, the flat Atlas, then the view made afresh on a later poll, starting on Low", async () => {
  NodeCls.prototype.getContext = glWorks;
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  sessionStorage.removeItem("padspan_la3d_lighter");
  const build = "?page=heal3", M = await reload(build), t0 = realNow();
  const LA = await import(pathToFileURL(join(WWW, "views", "live_aboard.js")).href + build);
  const one = cardAt(t0, 0, { house3d: H3(true, "atlas"), M });
  await waitFor(() => shows3d(one));
  const slot = LA.liveAboardSlot("atlas"), canvas = slot._state().canvas;
  // The browser takes the context away in the view's first seconds: it waits for it, drawing nothing; the next poll
  // keeps "start lighter" for the session.
  canvas.dispatchEvent({ type: "webglcontextlost", preventDefault() {} });
  const perfNow = performance.now, later = (ms) => { const at = perfNow.call(performance) + ms; performance.now = () => at; };
  const poll = (ms, wait) => { later(wait); try { return cardAt(t0, ms, { house3d: H3(true, "atlas"), M }); } finally { performance.now = perfNow; } };
  const soon = poll(5000, 5000);
  const waiting = { failed: slot.failed, lost: slot._state().lost, shown: shows3d(soon), early: slot.lostEarly,
                    lighter: sessionStorage.getItem("padspan_la3d_lighter") };
  const two = poll(16000, 16000);                        // a poll 15 s on, nothing given back: the flat Atlas
  const flat = { failed: slot.failed, shown: shows3d(two), why: why3d(two.c) };
  const early = cardAt(t0, 21000, { house3d: H3(true, "atlas"), M });   // the wait starts at the next poll, which sees it
  const notYet = cardAt(t0, 21000 + 59000, { house3d: H3(true, "atlas"), M });
  const afresh = cardAt(t0, 21000 + 61000, { house3d: H3(true, "atlas"), M });
  const back = await waitFor(() => shows3d(afresh));
  const fresh = LA.liveAboardSlot("atlas");
  check("heal: a lost context waits; never given back, the flat Atlas, then the view made afresh on a later poll, starting on Low",
    waiting.failed === null && waiting.lost === true && waiting.shown && waiting.early === true && waiting.lighter === build
    && flat.failed === "context_lost" && !flat.shown && /graphics were reset/.test(flat.why) && !shows3d(early) && !shows3d(notYet)
    && back && fresh !== slot && fresh.failed === null && fresh._state().measured.high === Infinity
    && JSON.stringify(sent.filter(n => n.startsWith("house3d_fallback:"))) === JSON.stringify(["house3d_fallback:context_lost"]),
    { waiting, flat, early: shows3d(early), back, fresh: fresh._state().measured, sent: [...sent] });
  // A loss later than 20 s after the view started never counts toward starting lighter; given back, the view carries on.
  sessionStorage.removeItem("padspan_la3d_lighter");
  later(25000);
  try { fresh._state().canvas.dispatchEvent({ type: "webglcontextlost", preventDefault() {} }); } finally { performance.now = perfNow; }
  const lostLate = { lost: fresh._state().lost, early: fresh.lostEarly };
  fresh._state().canvas.dispatchEvent({ type: "webglcontextrestored" });
  const after = cardAt(t0, 90000 + 5000, { house3d: H3(true, "atlas"), M });
  check("heal: a loss long after the start never counts; given back, the view carries on",
    lostLate.lost === true && lostLate.early === false && sessionStorage.getItem("padspan_la3d_lighter") === null
    && fresh.failed === null && fresh._state().lost === false && shows3d(after)
    // Given back: counted once (house3d_context_restored).
    && sent.filter(n => n === "house3d_context_restored").length === 1,
    { lostLate, lighter: sessionStorage.getItem("padspan_la3d_lighter"), failed: fresh.failed, lost: fresh._state().lost, sent: [...sent] });
  // The view made afresh by the try draws its frames and picks its quality: the try counted as one that worked.
  // One time per frame for every callback, as a browser gives them (and drawUntil): each its own, a view drawn
  // alongside made each frame look longer, and whether this passed hung on the cases before it.
  let at = 0;
  for (let i = 0; i < 80 && !sent.includes("house3d_retry:context_lost:ok"); i++) {
    at += 16;
    for (const fn of rafQueue.splice(0, rafQueue.length).filter(Boolean)) fn(at);
    await sleep(0);
  }
  check("heal: a try after a lost context that draws again is counted as one that worked",
    sent.includes("house3d_retry:context_lost:ok") && !sent.includes("house3d_retry:context_lost:fail"),
    { sent: [...sent], state: { profile: fresh._state().profile, measuring: fresh._state().measuring } });
  mapBtn(after.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas"));
});
await tryCase("heal: on a wall, a screen kept too slow is timed again after some minutes; elsewhere it waits for a tap", async () => {
  NodeCls.prototype.getContext = glWorks;
  const out = {};
  for (const [name, kiosk] of [["wall", true], ["desk", false]]) {
    const build = `?page=heal4${name}`;
    localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED);
    sessionStorage.setItem(FAILED, JSON.stringify({ build, why: "slow_gpu" }));
    const M = await reload(build), t0 = realNow(), h = () => ({ ...H3(true, "atlas"), kiosk });
    const one = cardAt(t0, 0, { house3d: h(), M });
    const first = /too slow/.test(why3d(one.c));
    // The words say which: a wall tries again by itself, a desk waits for a tap.
    const words = why3d(one.c);
    const soon = cardAt(t0, 170000, { house3d: h(), M });
    await sleep(30);
    const early = shows3d(soon) || loadsOf(build).length > 0;
    const later = cardAt(t0, 181000, { house3d: h(), M });
    out[name] = { first, words, soon: early, later: await waitFor(() => shows3d(later), kiosk ? 8000 : 400), kept: sessionStorage.getItem(FAILED) };
    if (out[name].later) mapBtn(later.c).click();
  }
  check("heal: on a wall, a screen kept too slow is timed again after some minutes; elsewhere it waits for a tap",
    out.wall.first && !out.wall.soon && out.wall.later && out.wall.kept === null && /Trying again by itself in 3 minutes\. Tap to try now\.$/.test(out.wall.words)
    && out.desk.first && !out.desk.soon && !out.desk.later && out.desk.kept !== null && /Tap to try again\.$/.test(out.desk.words), out);
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); sessionStorage.removeItem(FAILED);
});
await tryCase("heal: a wall that stays too slow gets three tries a page load; one whose 3D view then runs an hour gets them back", async () => {
  NodeCls.prototype.getContext = glWorks;
  const out = {};
  for (const name of ["capped", "lasts"]) {
    const build = `?page=heal5${name}`;
    const slow = () => sessionStorage.setItem(FAILED, JSON.stringify({ build, why: "slow_gpu" }));
    localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED);
    slow();
    const M = await reload(build), t0 = realNow(), h = () => ({ ...H3(true, "atlas"), kiosk: true });
    const at = async (sec, wait) => { const x = cardAt(t0, sec * 1000, { house3d: h(), M }); return { x, shown: await waitFor(() => shows3d(x), wait) }; };
    cardAt(t0, 0, { house3d: h(), M });
    // Each wait doubles: about 3, 9 and 21 minutes in; each try found too slow again (the verdict kept again).
    const tries = [];
    for (const sec of [181, 542, 1263]) {
      const r = await at(sec, 8000);
      tries.push(r.shown);
      if (name === "capped" || sec !== 1263) { slow(); cardAt(t0, (sec + 1) * 1000, { house3d: h(), M }); }
    }
    if (name === "lasts") {
      await at(1264, 400);                          // working: seen on this poll
      await at(1264 + 3601, 400);                   // and an hour on, still working
      slow();                                       // then too slow again, late one night
    }
    const after = [];
    for (const sec of [5000, 5181]) after.push((await at(sec, 1500)).shown);
    out[name] = { tries, after };
    const last = cardAt(t0, 5182 * 1000, { house3d: h(), M });
    if (shows3d(last)) mapBtn(last.c).click();
  }
  check("heal: a wall that stays too slow gets three tries a page load; one whose 3D view then runs an hour gets them back",
    JSON.stringify(out.capped) === JSON.stringify({ tries: [true, true, true], after: [false, false] })
    && JSON.stringify(out.lasts) === JSON.stringify({ tries: [true, true, true], after: [false, true] }), out);
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); sessionStorage.removeItem(FAILED);
});
await tryCase("pending: a 3D view still loading never mounts on a card from before the feature went off", async () => {
  // Its GL throws, so a mount anywhere would be counted as an error.
  NodeCls.prototype.getContext = glThrows;
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED);
  const M = await reload("?page=pending");
  const on = card({ house3d: H3(true, "atlas"), M });   // 3D wanted: the module starts loading
  const off = card({ house3d: H3(false, "atlas"), M });  // the next poll: the feature is off
  const loadedIt = await waitFor(() => loadsOf("?page=pending").length === 2);
  await sleep(150);
  const mounted = [on, off].some(x => x.c._all().some(n => n.classList && n.classList.contains("la3d")) || x.stage.style.display === "none");
  check("pending: a 3D view still loading never mounts on a card from before the feature went off",
    loadedIt && !mounted && sent.length === 0, { loadedIt, mounted, sent: [...sent] });
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(FAILED);
});
await tryCase("fallback: a GL that throws is an error, and the card still draws", async () => {
  // A context that answers nothing: three.js throws while starting up.
  NodeCls.prototype.getContext = function (kind, ...a) {
    return /webgl/i.test(String(kind)) ? new Proxy({}, { get: () => () => undefined }) : realGetContext.call(this, kind, ...a);
  };
  sent.length = 0;
  localStorage.setItem(PICK("builder"), "1");
  const one = card({ house3d: H3(true, "builder") });
  const counted = await waitFor(() => sent.includes("house3d_fallback:error"));
  const two = card({ house3d: H3(true, "builder") });
  check("fallback: a GL that throws is an error, and the card still draws", counted && /<svg/.test(two.svg)
    && two.stage.style.display !== "none" && one.stage.style.display !== "none" // With the house's size beside it (0.38.193), each once.
    && JSON.stringify(sent) === JSON.stringify(["house3d_fallback:error", "house3d_fallback_size:lt20"]),
    { counted, sent: [...sent] });
  NodeCls.prototype.getContext = realGetContext;
});

// The Plans tool's button in Mapping (S5 of the review of 2026-11-02): it must end on the flat Atlas.
await tryCase("plans: Open Mapping → Atlas leaves 3D for Map on that room, asking first if something is unsaved", async () => {
  installStubGL();
  localStorage.setItem(PICK("builder"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const page = "?page=plans-atlas";
  const M = await reload(page);
  const opened = [];
  const h = { ...H3(true, "builder", { ai_plans_enabled: true, atlas_3d_ai_task_entity: "ai_task.x" }), callWS: async () => ({}),
    openAtlasRoom: (fid, room) => opened.push([fid, room, localStorage.getItem(PICK("builder"))]) };
  const LA = await import(pathToFileURL(join(WWW, "views", "live_aboard.js")).href + page);
  const slot = LA.liveAboardSlot("builder");
  let handed = null;
  const attach = slot.attach;
  slot.attach = function(stage, p){ handed = p.plans || handed; return attach.call(this, stage, p); };
  card({ house3d: h, M });
  const got = await waitFor(() => handed && typeof handed.openAtlasRoom === "function");
  check("plans: the tool gets the button's way", got, handed);
  const real = slot.holdLeave;
  let go = null;
  slot.holdLeave = (fn) => { go = fn; return true; };
  handed.openAtlasRoom("main", "Hall");
  check("plans: something unsaved: asked first, nothing moves", typeof go === "function" && !opened.length && localStorage.getItem(PICK("builder")) === "1", { opened, pick: localStorage.getItem(PICK("builder")) });
  go();
  check("plans: then Map is picked before the Atlas opens on the room", JSON.stringify(opened) === JSON.stringify([["main", "Hall", "0"]]), opened);
  opened.length = 0;
  localStorage.setItem(PICK("builder"), "1");
  slot.holdLeave = () => false;
  handed.openAtlasRoom("main", "Kitchen");
  check("plans: nothing unsaved: straight there", JSON.stringify(opened) === JSON.stringify([["main", "Kitchen", "0"]]), opened);
  slot.holdLeave = real; slot.attach = attach;
  const none = { ...H3(true, "builder", { ai_plans_enabled: true, atlas_3d_ai_task_entity: "ai_task.x" }), callWS: async () => ({}) };
  localStorage.setItem(PICK("builder"), "1");
  handed = null;
  slot.attach = function(stage, p){ handed = p.plans || handed; return attach.call(this, stage, p); };
  card({ house3d: none, M });
  await waitFor(() => handed);
  check("plans: a host with no Atlas of its own offers no button", handed && handed.openAtlasRoom === null, handed);
  slot.attach = attach;
  localStorage.removeItem(PICK("builder"));
  NodeCls.prototype.getContext = realGetContext;
});

// The iPhone app's page (lights_panel.js _app): its 3D host says kiosk (nothing leads off the page) and app (a phone in a
// hand). The 3D view is handed both, through the map card, so it is no wall there: Explode is on as on a phone's map
// alone. A wall's host says kiosk alone, and the view stays a wall's (review 2026-12-23: the app's mark stopped at the
// map card, so the view on the app's page took itself for a wall).
await tryCase("app: the iPhone app's page hands the 3D view app beside kiosk, so it is no wall there; a wall's stays one", async () => {
  installStubGL();
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  localStorage.removeItem("padspan_la3d_explode");
  const page = "?page=app3d";
  const M = await reload(page);
  const LA = await import(pathToFileURL(join(WWW, "views", "live_aboard.js")).href + page);
  const slot = LA.liveAboardSlot("atlas");
  const attach = slot.attach;
  let handed = null;
  slot.attach = function(stage, p){ handed = p; return attach.call(this, stage, p); };
  const out = {};
  try {
    for (const [name, more] of [["app", { kiosk: true, app: true }], ["wall", { kiosk: true }]]) {
      handed = null;
      card({ house3d: { ...H3(true, "atlas"), mapOnly: true, ...more }, M });
      await waitFor(() => handed);
      out[name] = { kiosk: handed && handed.kiosk, app: handed && handed.app, explode: slot._state().levels.explodeOn };
    }
  } finally { slot.attach = attach; localStorage.removeItem(PICK("atlas")); }
  check("app: the iPhone app's page hands the 3D view app beside kiosk, so it is no wall there; a wall's stays one",
    out.app && out.app.kiosk === true && out.app.app === true && out.app.explode === true
    && out.wall && out.wall.kiosk === true && out.wall.app === false && out.wall.explode === false, out);
  NodeCls.prototype.getContext = realGetContext;
});

// Review 2026-11-11: one ⋯ per look. The flat Map's rail ⋯ steps aside while the 3D look shows (it has its own), and
// is there with the flat Map.
await tryCase("flat ⋯: hidden while the 3D look shows, there with the flat Map", async () => {
  const flatMore = (c) => c._all().find(n => typeof n.className === "string" && n.className.includes("la3d-flatmore"));
  // A fresh module on a screen with WebGL (nothing remembered from the fallback cases above).
  NodeCls.prototype.getContext = glThrows;
  sessionStorage.removeItem(FAILED); localStorage.removeItem(FAILED);
  const M = await reload("?page=flatmore");
  const opts = { house3d: H3(true, "atlas"), layoutV2: true, display: true, M, more: { screen: { slot: "atlas", shownAt: 1 } } };
  localStorage.setItem(PICK("atlas"), "1");
  const three = card(opts);
  localStorage.setItem(PICK("atlas"), "0");
  const flat = card(opts);
  localStorage.removeItem(PICK("atlas"));
  NodeCls.prototype.getContext = realGetContext;
  const a = flatMore(three.c), b = flatMore(flat.c);
  check("flat ⋯: hidden while the 3D look shows, there with the flat Map", !!a && !!b && a.style.display === "none" && b.style.display !== "none",
    { three: a && a.style.display, flat: b && b.style.display });
});

// ── graphics off: no WebGL2 in a browser that drew Live Aboard before ───────
// Chrome runs on with its graphics off after a graphics crash, until it is
// restarted (the owner's wall, 2026-12-16 to 12-20): a tap cannot help there.
const DRAWN = "padspan_la3d_drawn";
const NO_WEBGL = "This screen can't draw Live Aboard (no WebGL).";
// Every reason is followed by what happens next: the try it makes by itself, and that a tap tries now.
const NEXT = / (Trying again by itself in \d+ minutes?\. Tap to try now\.|Tap to try again\.)$/;
const says = (s, reason) => typeof s === "string" && s.startsWith(`${reason} `) && NEXT.test(s) && s.replace(NEXT, "") === reason;
const GRAPHICS_OFF = "This browser has switched its graphics off (it does that after a graphics crash). Restart the browser to get Live Aboard back.";
const WALL_LINE = "This wall screen's browser needs restarting.";
const H3K = () => ({ ...H3(true, "atlas"), kiosk: true });   // a wall's (?kiosk=1)
// The frames a shown view asks for, drawn as a browser draws them, 16 ms apart
// (the shim only queues them), until `done`.
let frameAt = 0;
async function drawUntil(done, rounds = 80){
  for (let i = 0; i < rounds && !done(); i++) {
    const at = (frameAt += 16);
    for (const fn of rafQueue.splice(0, rafQueue.length).filter(Boolean)) fn(at);
    await sleep(0);
  }
  return done();
}
const mapOf = (c) => c._all().find(n => isSwitch(n) && n.classList.contains("lv-zoomseg")).children.find(b => b.textContent === "Map");
const sessionKept = () => JSON.parse(sessionStorage.getItem(FAILED) || "null");
// The graphics review's 3D counters (2026-12-22, D4): what Auto chose, a full build's longest block, and how long the
// 3D view took to open on a page that opened on it (client_load), each from the view as it draws.
await tryCase("report: a view that draws counts what Auto chose, its build's longest block and its first open", async () => {
  rafQueue.length = 0;
  NodeCls.prototype.getContext = glWorks;
  sent.length = 0;
  delete globalThis.__padspanLoadSent; delete globalThis.__padspanTouched;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  sessionStorage.removeItem("padspan_la3d_lighter");
  const M = await reload("?page=report3d");
  const one = card({ house3d: H3(true, "atlas"), M });
  const shown = await waitFor(() => one.stage.style.display === "none");
  const drawn = await drawUntil(() => sent.some(n => n.startsWith("house3d_quality:")) && sent.some(n => n.startsWith("client_load:")));
  const words = (pre) => sent.filter(n => n.startsWith(pre));
  check("report: a view that draws counts what Auto chose, its build's longest block and its first open",
    // As often as house3d_opened, its sibling once per page load (each from the one drawing that decided).
    shown && drawn && words("house3d_quality:").length === words("house3d_opened").length
    && words("house3d_quality:").every(w => /^house3d_quality:(high_fast|high|low)$/.test(w))
    && words("house3d_rebuild:").length >= 1 && words("client_load:").length === 1 && /^client_load:atlas_3d:(lt1|1_3|3_6|6up)$/.test(words("client_load:")[0]),
    { shown, drawn, sent: [...sent] });
  mapOf(one.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas"));
});
await tryCase("report: a 3D view a person asked for after the page opened is no first open", async () => {
  rafQueue.length = 0;
  NodeCls.prototype.getContext = glWorks;
  sent.length = 0;
  delete globalThis.__padspanLoadSent;
  globalThis.__padspanTouched = true;                    // something on the page was pressed first
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const M = await reload("?page=report3d2");
  const one = card({ house3d: H3(true, "atlas"), M });
  await waitFor(() => one.stage.style.display === "none");
  await drawUntil(() => sent.some(n => n.startsWith("house3d_quality:")));
  check("report: a 3D view a person asked for after the page opened is no first open",
    !sent.some(n => n.startsWith("client_load:")), { sent: [...sent] });
  mapOf(one.c).click();
  delete globalThis.__padspanTouched;
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas"));
});
await tryCase("graphics off: a browser that never drew keeps today's words, kept for the browser; the view that opens marks it", async () => {
  rafQueue.length = 0;                                   // the frames earlier cards asked for are theirs: none is drawn here
  NodeCls.prototype.getContext = glNone;
  sent.length = 0;
  localStorage.removeItem(DRAWN); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  localStorage.setItem(PICK("atlas"), "1");
  const M = await reload("?page=neverdrew");
  card({ house3d: H3(true, "atlas"), M });               // no WebGL: remembered
  const one = card({ house3d: H3(true, "atlas"), M }), wall = card({ house3d: H3K(), M });
  const before = { why: why3d(one.c), title: seg3d(one.c).getAttribute("title"), wall: why3d(wall.c),
                   kept: JSON.parse(localStorage.getItem(FAILED) || "null"), session: sessionKept() };
  // WebGL there now: a tap on the reason tries again, and the view that opens marks this browser as one that drew it.
  NodeCls.prototype.getContext = glWorks;
  whyOf(one.c).click();
  const shown = await waitFor(() => loadsOf("?page=neverdrew").length === 2 && one.stage.style.display === "none");
  const unmarked = localStorage.getItem(DRAWN);
  const marked = await drawUntil(() => localStorage.getItem(DRAWN) === "1");
  check("graphics off: a browser that never drew keeps today's words, kept for the browser; the view that opens marks it",
    says(before.why, NO_WEBGL) && says(before.title, NO_WEBGL) && says(before.wall, NO_WEBGL) && before.kept && before.kept.why === "no_webgl"
    && before.session === null && shown && unmarked === null && marked && sent.includes("house3d_opened")
    && !sent.some(n => n.startsWith("house3d_gfx_off:")),
    { before, shown, unmarked, marked, sent: [...sent] });
  mapOf(one.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(FAILED);
});
await tryCase("graphics off: one that drew before and has no WebGL now says to restart the browser, on a wall one line more, kept for the session only", async () => {
  NodeCls.prototype.getContext = glNone;
  sent.length = 0;
  localStorage.setItem(DRAWN, "1");                      // as the view left it (the case above)
  localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  localStorage.setItem(PICK("atlas"), "1");
  const M = await reload("?page=drew");
  card({ house3d: H3(true, "atlas"), M });               // no WebGL: remembered for this session
  const one = card({ house3d: H3(true, "atlas"), M }), wall = card({ house3d: H3K(), M });
  const d = card({ house3d: H3(true, "atlas"), M, layoutV2: true, display: true });
  const rail = d.c._all().find(n => isSwitch(n) && n.classList.contains("lv-railbtn"));
  const off = { why: why3d(one.c), title: seg3d(one.c).getAttribute("title"), greyed: seg3d(one.c).getAttribute("aria-disabled"),
                rail: rail.getAttribute("title"), wall: why3d(wall.c), session: sessionKept(), local: localStorage.getItem(FAILED),
                sent: [...sent], loads: loadsOf("?page=drew").length };
  // The browser restarted, its graphics on again: nothing kept for it, so the same build looks again by itself.
  NodeCls.prototype.getContext = glWorks;
  sessionStorage.clear();
  const R = await reload("?page=drew#restarted");        // a fresh page of the same build
  const again = card({ house3d: H3(true, "atlas"), M: R });
  const back = await waitFor(() => loadsOf("?page=drew").length === 2 && again.stage.style.display === "none");
  check("graphics off: one that drew before and has no WebGL now says to restart the browser, on a wall one line more, kept for the session only",
    says(off.why, GRAPHICS_OFF) && says(off.title, GRAPHICS_OFF) && off.greyed === "true" && says(off.rail, GRAPHICS_OFF)
    // A wall tries again by itself while a try is left (it says so, and not yet that its browser needs restarting).
    && off.wall === `${GRAPHICS_OFF} Trying again by itself in 3 minutes. Tap to try now.` && off.session && off.session.build === "?page=drew" && off.session.why === "no_webgl"
    && off.local === null && JSON.stringify(off.sent) === JSON.stringify(["house3d_fallback:no_webgl", "house3d_gfx_off:shown"]) && off.loads === 0 && back,
    { off, back, loads: loadsOf("?page=drew") });
  mapOf(again.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas"));
});
await tryCase("graphics off: a session brought back with its tabs is looked at once more, and dropped with the graphics on again", async () => {
  // Chrome restored the tab and its sessionStorage after a relaunch (the wall's watchdog): the old note is there,
  // the graphics are on again: no tap needed.
  NodeCls.prototype.getContext = glWorks;
  sent.length = 0;
  localStorage.setItem(DRAWN, "1"); localStorage.removeItem(FAILED);
  sessionStorage.setItem(FAILED, JSON.stringify({ build: "?page=restored", why: "no_webgl" }));
  localStorage.setItem(PICK("atlas"), "1");
  const M = await reload("?page=restored");
  const one = card({ house3d: H3(true, "atlas"), M });
  const shown = await waitFor(() => loadsOf("?page=restored").length === 2 && one.stage.style.display === "none");
  check("graphics off: a session brought back with its tabs is looked at once more, and dropped with the graphics on again",
    shown && why3d(one.c) === "" && sessionKept() === null && !sent.includes("house3d_fallback:no_webgl")
    && JSON.stringify(sent.filter(n => n.startsWith("house3d_gfx_off:"))) === JSON.stringify(["house3d_gfx_off:back_auto"]),
    { shown, why: why3d(one.c), session: sessionKept(), sent: [...sent], loads: loadsOf("?page=restored") });
  mapOf(one.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); sessionStorage.removeItem(FAILED);
});
await tryCase("graphics off: a tap still tries again and forgets what was kept", async () => {
  let looks = 0;                                         // each time WebGL2 is asked for
  NodeCls.prototype.getContext = function (kind, ...a) {
    if (/webgl/i.test(String(kind))) { looks++; return null; }
    return realGetContext.call(this, kind, ...a);
  };
  sent.length = 0;
  localStorage.setItem(DRAWN, "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  localStorage.setItem(PICK("atlas"), "1");
  const M = await reload("?page=offtap");
  card({ house3d: H3(true, "atlas"), M });               // no WebGL: remembered for this session
  const one = card({ house3d: H3(true, "atlas"), M });
  const before = { looks, why: why3d(one.c), session: sessionKept() };
  seg3d(one.c).click();                                  // the graphics still off: looked at once more, and said again
  const still = { looks, why: why3d(one.c), session: sessionKept(), greyed: seg3d(one.c).getAttribute("aria-disabled"), sent: [...sent] };
  NodeCls.prototype.getContext = glWorks;                // on again: a tap on the reason forgets it, and the view shows
  whyOf(one.c).click();
  const forgot = sessionKept();
  const shown = await waitFor(() => loadsOf("?page=offtap").length === 2 && one.stage.style.display === "none");
  check("graphics off: a tap still tries again and forgets what was kept",
    says(before.why, GRAPHICS_OFF) && before.session && before.session.why === "no_webgl"
    && still.looks === before.looks + 1 && says(still.why, GRAPHICS_OFF) && still.greyed === "true" && still.session && still.session.why === "no_webgl"
    && forgot === null && shown && why3d(one.c) === "" && localStorage.getItem(FAILED) === null
    && JSON.stringify(still.sent) === JSON.stringify(["house3d_fallback:no_webgl", "house3d_gfx_off:shown"])
    && JSON.stringify(sent) === JSON.stringify(["house3d_fallback:no_webgl", "house3d_gfx_off:shown", "house3d_gfx_off:back_tap"]),
    { before, still, forgot, shown, why: why3d(one.c), sent: [...sent] });
  mapOf(one.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(DRAWN); sessionStorage.removeItem(FAILED);
});

// ── an error heals too (2026-12-24): a kiosk wall stayed flat until someone restarted its browser ──
await tryCase("heal: an error tries again by itself after its wait, as the others do; drawn, it counts as a try that worked", async () => {
  NodeCls.prototype.getContext = glThrows;
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const build = "?page=heal8", M = await reload(build), t0 = realNow(), h = () => ({ ...H3(true, "atlas"), kiosk: true });
  cardAt(t0, 0, { house3d: h(), M });
  await waitFor(() => sent.includes("house3d_fallback:error"));
  const one = cardAt(t0, 1000, { house3d: h(), M });       // the next poll sees it: its wait starts
  const words = why3d(one.c);
  NodeCls.prototype.getContext = glWorks;                  // whatever threw is gone
  const soon = cardAt(t0, 50000, { house3d: h(), M });
  await sleep(30);
  const early = shows3d(soon);
  const later = cardAt(t0, 62000, { house3d: h(), M });
  const back = await waitFor(() => shows3d(later), 8000);
  const drawn = back && await drawUntil(() => sent.includes("house3d_retry:error:ok"));
  check("heal: an error tries again by itself after its wait, as the others do; drawn, it counts as a try that worked",
    says(words, "Live Aboard stopped with an error.") && /Trying again by itself in 1 minute\./.test(words) && !/Reload/.test(words)
    && !early && back && drawn && !sent.includes("house3d_retry:error:fail"), { words, early, back, drawn, sent: [...sent] });
  if (back) mapBtn(later.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas"));
});
await tryCase("retry: a tap on an error's reason, or on the greyed button, tries again now", async () => {
  NodeCls.prototype.getContext = glThrows;
  sent.length = 0;
  localStorage.setItem(PICK("atlas"), "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  const M = await reload("?page=retry3");
  card({ house3d: H3(true, "atlas"), M });
  await waitFor(() => sent.includes("house3d_fallback:error"));
  const one = card({ house3d: H3(true, "atlas"), M });
  const before = why3d(one.c);
  NodeCls.prototype.getContext = glWorks;
  whyOf(one.c).click();
  const shown = await waitFor(() => one.stage.style.display === "none" && one.c._all().some(n => n.classList && n.classList.contains("la3d")));
  check("retry: a tap on an error's reason, or on the greyed button, tries again now",
    says(before, "Live Aboard stopped with an error.") && shown && why3d(one.c) === "", { before, shown, after: why3d(one.c) });
  if (shown) mapBtn(one.c).click();
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas"));
});
await tryCase("words: every kind says what stopped it and what happens next, never to reload", async () => {
  const src = (await import("node:fs")).readFileSync(join(WWW, "views", "lights_map.js"), "utf8");
  const block = src.slice(src.indexOf("const _LA_WHY = {"), src.indexOf("// A hold then a drag in 3D dims"));
  check("words: every kind says what stopped it and what happens next, never to reload",
    !/Reload/.test(block) && ["no_webgl", "slow_gpu", "context_lost", "error", "load"].every(k => new RegExp(`\\b${k}:`).test(block))
    && /Trying again by itself in \{n\} minutes\. Tap to try now\./.test(block) && /Tap to try again\./.test(block), { block: block.slice(0, 400) });
});

// The review of 2026-12-24 (C1, B2): a wall's graphics-off words never say both "restart" and "trying again"; the iPhone
// app's page (kiosk, not a wall) neither tries no WebGL by itself nor says the wall's line.
await tryCase("graphics off: a wall tries no WebGL again by itself, then says its browser needs restarting; the app page waits for a tap", async () => {
  let looks = 0;
  NodeCls.prototype.getContext = function (kind, ...a) {
    if (/webgl/i.test(String(kind))) { looks++; return null; }
    return realGetContext.call(this, kind, ...a);
  };
  sent.length = 0;
  localStorage.setItem(DRAWN, "1"); localStorage.removeItem(FAILED); sessionStorage.removeItem(FAILED);
  localStorage.setItem(PICK("atlas"), "1");
  const M = await reload("?page=walloff"), t0 = realNow();
  const wall = () => ({ ...H3K() }), app = () => ({ ...H3K(), app: true });
  cardAt(t0, 0, { house3d: wall(), M });
  const first = { wall: why3d(cardAt(t0, 1000, { house3d: wall(), M }).c), app: why3d(cardAt(t0, 1000, { house3d: app(), M }).c) };
  const l0 = looks;
  const appLater = why3d(cardAt(t0, 200000, { house3d: app(), M }).c);   // the app page's poll: no try made by itself
  const appLooks = looks - l0;
  // A wall's tries, about 3, 9 and 21 minutes in: each finds no WebGL again; then none is left.
  for (const sec of [181, 542, 1263]) cardAt(t0, sec * 1000, { house3d: wall(), M });
  const tried = looks - l0 - appLooks;
  const after = why3d(cardAt(t0, 1300 * 1000, { house3d: wall(), M }).c);
  check("graphics off: a wall tries no WebGL again by itself, then says its browser needs restarting; the app page waits for a tap",
    first.wall === `${GRAPHICS_OFF} Trying again by itself in 3 minutes. Tap to try now.` && first.app === `${GRAPHICS_OFF} Tap to try again.`
    && appLater === `${GRAPHICS_OFF} Tap to try again.` && appLooks === 0 && tried >= 3
    && after === `${GRAPHICS_OFF} ${WALL_LINE} Tap to try again.` && sent.includes("house3d_retry:no_webgl:fail"),
    { first, appLater, appLooks, tried, after, sent: [...sent] });
  NodeCls.prototype.getContext = realGetContext;
  localStorage.removeItem(PICK("atlas")); localStorage.removeItem(DRAWN); sessionStorage.removeItem(FAILED);
});

process.stdout.write(JSON.stringify({ cases, failures, loaded: threeLoads().map(u => u.replace(/^.*\/padspan-ha\//, "")) }) + "\n", () => process.exit(failures.length ? 1 : 0));   // exit only once the result is written (a pipe holds 64 KiB)
