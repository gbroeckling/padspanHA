// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// No screen but setting up and lining up shows a plan's picture (the owner, 2026-12-22), checked on what the screens
// really draw: every way to a plan picture's link hands out a sentinel (ctx.helpers.mapImageUrl, the maps_image_urls
// and maps_list answers), the screens are rendered, and every node made while each draws is searched for it: its
// markup, text, attributes, style and any string set on it (img.src). tests/test_photo_divorce.py runs it.
//
//   node no_plan_pictures.mjs <www dir> <sentinel>
//
// Prints one JSON line: {screen: {error, hits: [where the sentinel was], html: the markup made, calls: mapImageUrl's}}.

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
const SENT = process.argv[3];
install(globalThis);

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined || c === false) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}

// Any helper or action not given: a node or "" (never thenable), so a screen draws on.
function any() {
  const fn = () => document.createElement("span");
  return new Proxy(fn, {
    get(_t, k) {
      if (k === Symbol.toPrimitive || k === "toString") return () => "";
      if (k === "then") return undefined;
      return any();
    },
  });
}
const loose = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : any()) });

// ── every node a screen makes, and every string on it ────────────────────────
let made = [];
const realCreate = document.createElement, realNS = document.createElementNS, RealImage = globalThis.Image;
document.createElement = (t) => { const n = realCreate(t); made.push(n); return n; };
document.createElementNS = (ns, t) => { const n = realNS(ns, t); made.push(n); return n; };
globalThis.Image = class extends RealImage { constructor() { super(); made.push(this); } };

function strings(n) {
  const out = [];
  for (const [k, v] of Object.entries(n)) if (typeof v === "string" && v) out.push([k, v]);
  for (const [k, v] of Object.entries(n.attributes || {})) out.push(["@" + k, String(v)]);
  const css = n.style && n.style.cssText;
  if (css) out.push(["style", css]);
  return out;
}
const hitsIn = (nodes) => nodes.flatMap(n => strings(n).filter(([, v]) => v.includes(SENT))
  .map(([k, v]) => `<${n.localName}> ${k}: ${v.slice(Math.max(0, v.indexOf(SENT) - 80), v.indexOf(SENT) + 40)}`));

// ── a house: two floors drawn from their rooms, a floor traced only on its plan, a floor with a plan and no room ─
const SQ = (ox, oy, w, h) => ({ origin_x_m: ox, origin_y_m: oy, scale_x_m: w, scale_y_m: h, rotation_rad: 0, shear_rad: 0 });
const RECT = (fid, x0, y0, x1, y1) => ({ type: "poly", floor_id: fid, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const PLAN = (id, fid, z, extra) => ({
  id, name: `${id}.jpg`, floor_id: fid, image: { filename: `${id}.jpg`, width: 1000, height: 800 },
  stack: { scale: 1, scale_x_adj: 1, ref_ar: 0.8, rotation: 0, x_offset: 0, y_offset: 0, z_level: z, floor_id: fid },
  receivers: [{ id: `r_${id}`, source: "AA:01", label: "Kitchen", x: 0.4, y: 0.5 }], rf_barriers: [], ...extra,
});
const MAPS = [
  PLAN("Electrical", "main", 0, { room_bounds: { Kitchen: { type: "poly", points: [[0, 0], [1, 0], [1, 1], [0, 1]] } } }),
  PLAN("Valance1", "main", 0, {}),
  PLAN("Upper", "upper", 1, { room_bounds: { Den: { type: "poly", points: [[0.1, 0.1], [0.6, 0.1], [0.6, 0.7], [0.1, 0.7]] },
                                             Nook: { type: "circle", cx: 0.8, cy: 0.5, r: 0.1 } } }),
  PLAN("Basement", "basement", -1, {}),
];
const MODEL = {
  floors: [{ id: "basement", name: "Basement", level: -1 }, { id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }],
  areas: [], room_meta: {},
  room_geometry_m: { Kitchen: RECT("main", 0, 0, 10, 8), Garage: RECT("main", 10, 0, 18, 8) },
  map_transforms: { Electrical: SQ(0, 0, 10, 8), Valance1: SQ(10, 0, 8, 8), Upper: SQ(0, 0, 12, 9), Basement: SQ(0, 0, 9, 7) },
  scanner_positions_m: { "AA:01": { x_m: 4, y_m: 3, z_m: 2.4, floor_id: "main" }, "AA:02": { x_m: 14, y_m: 5, z_m: 2.4, floor_id: "main" } },
  floor_elevations: { basement: 0, main: 3, upper: 6 },
  rf_barriers_m: [], light_positions_m: {}, beacon_positions_m: {}, scanners: {},
};
const READ = (a, b) => [{ source: "AA:01", name: "kitchen-esp", mean_rssi: a, rssi_samples: [a, a] },
                        { source: "AA:02", name: "garage-esp", mean_rssi: b, rssi_samples: [b, b] }];
const POINTS = [
  { id: "p1", map_id: "Electrical", x_frac: 0.3, y_frac: 0.4, x_m: 3, y_m: 3.2, floor_id: "main", room: "Kitchen", label: "", scanner_readings: READ(-55, -80) },
  { id: "p2", map_id: "Valance1", x_frac: 0.5, y_frac: 0.5, x_m: 14, y_m: 4, floor_id: "main", room: "Garage", label: "", scanner_readings: READ(-79, -52) },
  { id: "p3", map_id: "", x_frac: 0.5, y_frac: 0.5, x_m: 6, y_m: 6, floor_id: "main", room: "Kitchen", label: "[robot] r1 Kitchen", scanner_readings: READ(-60, -75) },
  { id: "p4", map_id: "Electrical", x_frac: 0.8, y_frac: 0.2, floor_id: "main", room: "Kitchen", label: "", scanner_readings: READ(-62, -70) },
  { id: "p5", map_id: "Upper", x_frac: 0.3, y_frac: 0.3, x_m: 3.6, y_m: 2.7, floor_id: "upper", room: "Den", label: "", scanner_readings: READ(-70, -85) },
];
// Each plan's points checked against each other (calibration_get's plan_quality, Health's rows): Model shows a floor's
// plans under it; a plan with no point on any floor shown (Gone) is under none.
const PLAN_QUALITY = [
  { map_id: "Electrical", map_name: "Electrical.jpg", point_count: 2, mean_error_m: 0.8, max_error_m: 1.9 },
  { map_id: "Valance1", map_name: "Valance1.jpg", point_count: 1, mean_error_m: null, max_error_m: null },
  { map_id: "Upper", map_name: "Upper.jpg", point_count: 1, mean_error_m: 2.5, max_error_m: 3.1 },
  { map_id: "Gone", map_name: "Gone.jpg", point_count: 3, mean_error_m: 1.0, max_error_m: 1.5 },
];
const URLS = Object.fromEntries(MAPS.map(m => [m.id, `${SENT}/${m.id}.jpg`]));
const SNAP = {
  rooms: [{ name: "Kitchen" }, { name: "Garage" }], tags: [], data_mode: "live",
  radios: [{ source: "AA:01", name: "kitchen-esp", area_name: "Kitchen" }],
  objects: { list: [{ key: "ble:AA:BB:CC:DD:EE:01", address: "AA:BB:CC:DD:EE:01", kind: "ble", name: "Phone", user_label: "Phone",
                      identified: true, room: "Kitchen", x_m: 4, y_m: 3, floor_id: "main", rssi: -60, age_s: 2,
                      all_addresses: ["AA:BB:CC:DD:EE:01"], sources: [{ source: "AA:01", rssi: -60, age_s: 2 }] }], summary: {} },
  ble: { radios: [{ source: "AA:01", name: "kitchen-esp", area_name: "Kitchen" }, { source: "AA:02", name: "garage-esp", area_name: "Garage" }],
         advertisements: [{ address: "AA:BB:CC:DD:EE:01", source: "AA:01", rssi: -60, age_s: 2 }] },
};
const STATE = () => structuredClone({
  dataMode: "live", timing: {}, buildId: "npp", appVersion: "0", _modelLoaded: true, complexity: "advanced",
  settings: { data_mode: "live", overview_2d_mode: true, hidden_map_ids: [], calibration_room_walk: true, radio_map_enabled: false },
  model: MODEL, maps: { list: MAPS }, live: { snapshot: SNAP }, calibration: { points: POINTS, model: {}, plan_quality: PLAN_QUALITY },
  roomTagMap: {}, _2dFocusIdx: 0, _ctx: {},
});

let calls = 0;
function makeCtx(state) {
  const answer = async (msg) => {
    const type = typeof msg === "string" ? msg : msg && msg.type;
    if (String(type).endsWith("maps_image_urls")) return { image_urls: URLS };
    if (String(type).endsWith("maps_list")) return { maps: MAPS, image_urls: URLS };
    return {};
  };
  return loose({
    hass: { states: {}, user: { is_admin: true }, connection: { sendMessagePromise: answer } },
    state,
    helpers: loose({
      el, esc: (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
      mapImageUrl: (m) => { calls++; return `${SENT}/${(m && m.id) || "x"}.jpg`; },
      radioShortId: (s) => String(s || "").slice(-5), helpBtn: () => el("button", {}, "?"), isScanner: () => false,
      scannerAddrs: () => new Set(), scannerStatus: () => "ok", roomColor: () => "#52b788", errorText: String,
      pill: (s) => el("span", {}, String(s ?? "")),
    }),
    actions: loose({
      callWS: answer, wsCall: answer, renderRooms: () => {}, renderNav: () => {}, refreshSnapshot: async () => {},
      modelRefresh: async () => {}, calibrationGet: async () => state.calibration, telemetryEvent: () => {},
    }),
    toast: () => {},
  });
}

async function screen(name, draw) {
  made = [];
  calls = 0;
  let error = null, root = null;
  try {
    root = await draw();
    await flush();
  } catch (e) { error = String((e && e.stack) || e); }
  const nodes = [...new Set([...made, ...(root && root._all ? [root, ...root._all()] : [])])];
  return [name, { error, hits: hitsIn(nodes), html: nodes.map(n => n.innerHTML || "").filter(Boolean).join("\n"),
                  text: root && root.textContent ? root.textContent : "", calls }];
}

const view = async (file) => import(pathToFileURL(join(WWW, "views", file)).href);
const CAL = await view("calibration.js");
const SET = await view("settings.js");
const PV = await view("plan_viewer.js");

const calib = (tab, extra) => async () => {
  const st = STATE();
  st.view = "calibration";
  st._calib = { tab, deviceId: "ble:AA:BB:CC:DD:EE:01", deviceLabel: "Phone", mapId: "Electrical", _floorId: "main", duration: 15,
                pinX: 3, pinY: 4, pinFloor: "main", pinRoom: "Kitchen", pinLabel: "", collecting: false, stopFlag: false,
                readings: null, savedThisSession: 0, ...extra };
  const ctx = makeCtx(st);
  let r = CAL.render(ctx);
  // The Radio verifier loads on first use (calibration.js _radiosTab), then draws on the next render.
  for (let i = 0; tab === "radios" && i < 100 && r.textContent.includes("Loading…"); i++) {
    await new Promise((res) => globalThis._realSetTimeout(res, 10));
    r = CAL.render(ctx);
  }
  return r;
};

const out = Object.fromEntries([
  await screen("calibration:setup", calib("setup")),
  await screen("calibration:pin", calib("pin")),
  await screen("calibration:roam", calib("roam")),
  await screen("calibration:model", calib("model")),
  await screen("calibration:radios", calib("radios")),
  // A floor whose rooms are traced on its plan only, and one with a plan with a scale and no room yet.
  await screen("calibration:pin:traced", calib("pin", { _floorId: "upper", mapId: "Upper", pinX: 2, pinY: 2, pinFloor: "upper" })),
  await screen("calibration:roam:outline", calib("roam", { _floorId: "basement", mapId: "Basement", pinX: null, pinY: null })),
  await screen("settings:scannermap", async () => {
    const st = STATE();
    st.view = "settings";
    st._settingsTab = "scannermap";
    return SET.render(makeCtx(st));
  }),
  await screen("overview:flat", async () => {
    const st = STATE();
    st.view = "overview";
    const ctx = makeCtx(st);
    const r = PV.render2DMap(ctx, { esc: ctx.helpers.esc, renderRoomGrid: () => el("div", {}, "grid"), radios: SNAP.ble.radios,
                                    sid: (s) => String(s || "").slice(-5) });
    // Every layer button pressed: its Map button (gone since 2026-12-22) drew the plans' pictures only when pressed.
    for (const b of made.filter(n => n.localName === "button")) b.click();
    return r;
  }),
  // The check itself: a picture drawn the ways a screen could draw one is found.
  await screen("control", async () => {
    const ctx = makeCtx(STATE());
    const a = el("div"); a.innerHTML = `<svg><image href="${ctx.helpers.mapImageUrl(MAPS[0])}"/></svg>`;
    const b = new Image(); b.src = URLS.Valance1;
    const c = document.createElementNS("http://www.w3.org/2000/svg", "image"); c.setAttribute("href", URLS.Upper);
    const d = el("div"); d.style.backgroundImage = `url(${URLS.Basement})`;
    return el("div", {}, [a, c, d]);
  }),
]);
console.log(JSON.stringify(out));
