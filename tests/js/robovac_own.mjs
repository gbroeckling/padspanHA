// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The robot's map and its own settings on the robovac card
// (views/robovac_own.js), RUN through the card against a fake Home Assistant:
// the map camera's picture, read again only every MAP_EVERY_MS; no camera, a
// plain line; Robot / House / Both, each offered only where it can be drawn,
// the pick kept per browser; Both putting a known room corner where the
// link's fit and the camera's calibration points say; the robot's own
// settings from its device's entities (unavailable, hidden, other devices and
// other kinds left out), folded until opened, each control calling its
// service with its data, a resetting button asking first; and its words in
// German.
//
// usage: robovac_own.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_own.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
globalThis.CustomEvent = class { constructor(type, o) { this.type = type; Object.assign(this, o || {}); } };
// Pictures load when the test says so, at the size it gives.
const images = [];
globalThis.Image = class { constructor() { this.onload = null; this.onerror = null; images.push(this); } };
const loadAll = (w, h) => { for (const im of images.splice(0)) { im.naturalWidth = w; im.naturalHeight = h; if (im.onload) im.onload(); } };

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
const O = await import(pathToFileURL(join(WWW, "views", "robovac_own.js")).href);
const L2 = await import(pathToFileURL(join(WWW, "views", "robovac_link.js")).href);
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const sheet = () => all(document.body, "div").find(d => d.className === "ps-robovac-card");
const btn = (label) => all(sheet(), "button").find(b => b.textContent === label);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await tick(); await tick(); };
const fire = async (n, ev) => { for (const f of (n._listeners[ev] || []).slice()) await f({ stopPropagation() {}, target: n }); await tick(); await tick(); };
const svgNode = () => all(sheet(), "div").find(d => String(d.innerHTML || "").startsWith("<svg"));
const pictures = () => all(sheet(), "img");

// The robot: robot units (mm) → picture pixels, by its camera's calibration points: px = 100 + x / 50, 200 + y / 50.
const CAL = [{ vacuum: { x: 0, y: 0 }, map: { x: 100, y: 200 } }, { vacuum: { x: 1000, y: 0 }, map: { x: 120, y: 200 } },
  { vacuum: { x: 0, y: 1000 }, map: { x: 100, y: 220 } }];
// The link's to_m: robot mm → world metres, turned a quarter (11 - y / 1000, x / 1000 - 2).
const TO_M = [0, -0.001, 11, 0.001, 0, -2];
const FLOOR_MAP = { floor_id: "main", to_m: TO_M, rooms: {
  Kitchen: { type: "poly", floor_id: "main", points_m: [[1, 4], [5, 4], [5, 9], [1, 9]] },
  Den: { type: "circle", floor_id: "main", cx_m: 8, cy_m: 6, r_m: 1.5 } } };
const PIC = "/api/camera_proxy/camera.mova_p10_map?token=abc";
const P = "MOVA P10 Pro Ultra";
const ent = (device_id, extra) => ({ device_id, ...(extra || {}) });
const state = (s, attrs) => ({ state: s, attributes: attrs || {} });
function home({ camera = true, cal = CAL } = {}) {
  return {
    devices: { d1: { name: P, name_by_user: null }, d2: { name: "Hall lamp" } },
    entities: {
      "vacuum.mova_p10": ent("d1"),
      "camera.mova_p10_map": ent("d1"),
      "select.mova_p10_cleaning_mode": ent("d1"),
      "select.mova_p10_suction_level": ent("d1"),
      "number.mova_p10_volume": ent("d1"),
      "switch.mova_p10_dnd": ent("d1"),
      "time.mova_p10_dnd_start": ent("d1"),
      "button.mova_p10_reset_main_brush": ent("d1"),
      "button.mova_p10_start_fast_mapping": ent("d1"),
      "switch.mova_p10_child_lock": ent("d1"),                 // unavailable: left out
      "select.mova_p10_hidden_thing": ent("d1", { hidden: true }),   // hidden: left out
      "sensor.mova_p10_battery": ent("d1"),                     // a sensor: not a setting
      "switch.hall_lamp": ent("d2"),                            // another device
    },
    states: {
      "vacuum.mova_p10": state("docked", { friendly_name: P }),
      ...(camera ? { "camera.mova_p10_map": state("idle", { entity_picture: PIC, calibration_points: cal }) } : {}),
      "select.mova_p10_cleaning_mode": state("sweeping_and_mopping", { friendly_name: `${P} Cleaning mode`, options: ["sweeping", "mopping", "sweeping_and_mopping"] }),
      "select.mova_p10_suction_level": state("standard", { friendly_name: `${P} Suction level`, options: ["quiet", "standard", "strong", "turbo"] }),
      "number.mova_p10_volume": state("0", { friendly_name: `${P} Volume`, min: 0, max: 100, step: 1, unit_of_measurement: "%" }),
      "switch.mova_p10_dnd": state("on", { friendly_name: `${P} DND` }),
      "time.mova_p10_dnd_start": state("22:00:00", { friendly_name: `${P} DND start` }),
      "button.mova_p10_reset_main_brush": state("unknown", { friendly_name: `${P} Reset main brush` }),
      "button.mova_p10_start_fast_mapping": state("unknown", { friendly_name: `${P} Start fast mapping` }),
      "switch.mova_p10_child_lock": state("unavailable", { friendly_name: `${P} Child lock` }),
      "select.mova_p10_hidden_thing": state("a", { friendly_name: `${P} Hidden thing`, options: ["a"] }),
      "sensor.mova_p10_battery": state("96", { friendly_name: `${P} Battery` }),
      "switch.hall_lamp": state("off", { friendly_name: "Hall lamp" }),
    },
  };
}
function fakeHass(status, ha) {
  const sent = [], services = [];
  return {
    sent, services, ...ha,
    user: { is_admin: true },
    callWS: async (msg) => { sent.push(msg); return msg.type === "padspan_ha/vacuum_robot_status" ? status : { ok: true }; },
    callService: async (domain, service, data) => { services.push({ domain, service, data }); },
  };
}
const DREAME = (extra) => ({ ...FIX("status_dreame"), live: { x_m: 3, y_m: 6, floor_id: "main" }, ...(extra || {}) });
async function open(status, ha) {
  const hass = fakeHass(status, ha);
  RC.openRobovacCard({ hass, kiosk: false, toast: () => {} }, { lines: [] });
  await tick(); await tick();
  return hass;
}

// The map camera's picture, alone (no floor to draw): no switch; read again only once each MAP_EVERY_MS.
{
  localStorage.clear(); images.length = 0;
  const realNow = Date.now;
  let now = 1_000_000_000_000;
  Date.now = () => now;
  const hass = await open(DREAME(), home());
  const text = sheet().textContent;
  check("map-robot", text.includes("The robot's map") && text.includes("Reading the robot's map…"), text);
  check("map-robot", !btn("House") && !btn("Both") && !btn("Robot"), "one view: no switch");
  check("map-robot", images.length === 1 && images[0].src === PIC + "&ps=" + Math.floor(now / O.MAP_EVERY_MS), images.map(i => i.src));
  loadAll(400, 300);
  const img = pictures()[0];
  check("map-robot", img && img.src.startsWith(PIC + "&ps=") && img.alt === "The robot's map", img && img.src);
  // The card drawn again within the same ten seconds reads nothing more; ten seconds on, the picture once more.
  await press(btn("Dock"));
  check("map-robot", images.length === 0 && pictures()[0] === img, images.length);
  now += O.MAP_EVERY_MS;
  await press(btn("Dock"));
  check("map-robot", images.length === 1 && images[0].src !== img.src, images.map(i => i.src));
  loadAll(400, 300);
  check("map-robot", pictures()[0] === img && img.src === PIC + "&ps=" + Math.floor(now / O.MAP_EVERY_MS), img.src);
  // Closed: nothing reads it again.
  RC.closeRobovacCard();
  check("map-robot", !sheet(), "closed");
  Date.now = realNow;
  void hass;
}

// No map camera and no floor: a plain line, no picture. A robot running Valetudo at its address: its own line.
{
  localStorage.clear(); images.length = 0;
  await open(DREAME(), home({ camera: false }));
  let text = sheet().textContent;
  check("map-none", text.includes("Its Home Assistant integration has no map camera for it, and its map isn't linked onto a floor yet."), text);
  check("map-none", pictures().length === 0 && images.length === 0 && !svgNode(), "nothing drawn");
  RC.closeRobovacCard();
  await open(FIX("status_rest"), home());
  text = sheet().textContent;
  check("map-none", text.includes("The robot's map shows here for a robot through Home Assistant with a map camera, or once its map is linked onto a floor.")
    && images.length === 0, text);
  RC.closeRobovacCard();
}

// Robot / House / Both: which are offered when, the pick kept per browser.
{
  localStorage.clear(); images.length = 0;
  // Linked onto a floor, with no camera: House alone, drawn at once (no switch).
  await open(DREAME({ floor_map: FLOOR_MAP }), home({ camera: false }));
  let svg = svgNode();
  check("map-views", !btn("Robot") && !btn("Both") && !btn("House") && svg && svg.innerHTML.includes(">Kitchen<") && svg.innerHTML.includes(">Den<")
    && svg.innerHTML.includes('data-robot-now="1" cx="3" cy="6"') && !svg.innerHTML.includes("data-robot-picture"), svg && svg.innerHTML);
  RC.closeRobovacCard();
  // A camera whose points can't line it up (a map not loaded yet: every point on one pixel): Robot and House only.
  const flat = CAL.map(p => ({ ...p, map: { x: 5, y: 5 } }));
  await open(DREAME({ floor_map: FLOOR_MAP }), home({ cal: flat }));
  check("map-views", btn("Robot") && btn("House") && !btn("Both"), all(sheet(), "button").map(b => b.textContent));
  RC.closeRobovacCard();
  // All three: Robot first; House drawn and remembered; Both drawn once its picture has loaded.
  images.length = 0;
  await open(DREAME({ floor_map: FLOOR_MAP }), home());
  check("map-views", btn("Robot") && btn("House") && btn("Both") && btn("Robot").getAttribute("aria-pressed") === "true", "three, Robot first");
  check("map-views", sheet().textContent.includes("Reading the robot's map…") && !svgNode(), "Robot: its picture");
  await press(btn("House"));
  check("map-views", localStorage.getItem(O.VIEW_KEY) === "house" && btn("House").getAttribute("aria-pressed") === "true"
    && svgNode() && !svgNode().innerHTML.includes("data-robot-picture") && pictures().length === 0, localStorage.getItem(O.VIEW_KEY));
  await press(btn("Both"));
  check("map-views", localStorage.getItem(O.VIEW_KEY) === "both" && sheet().textContent.includes("Reading the robot's map…"), sheet().textContent);
  loadAll(400, 300);
  svg = svgNode();
  check("map-views", svg && svg.innerHTML.includes("data-robot-picture") && svg.innerHTML.includes(">Kitchen<")
    && svg.innerHTML.includes("token=abc&amp;ps="), svg && svg.innerHTML);
  RC.closeRobovacCard();
  // Opened again: the pick kept.
  await open(DREAME({ floor_map: FLOOR_MAP }), home());
  check("map-views", btn("Both").getAttribute("aria-pressed") === "true", "kept per browser");
  // Not offered on this robot any more (no camera): the first it offers, the pick left as it was.
  RC.closeRobovacCard();
  await open(DREAME({ floor_map: FLOOR_MAP }), home({ camera: false }));
  check("map-views", svgNode() && localStorage.getItem(O.VIEW_KEY) === "both", "House shown");
  RC.closeRobovacCard();
}

// Both: the robot's picture where the link's fit puts it. Kitchen's corner (5, 4) is robot point (6000, 6000) by the
// link's to_m, so picture pixel (220, 320) by the camera's points; the picture's transform puts that pixel there.
{
  localStorage.setItem(O.VIEW_KEY, "both"); images.length = 0;
  await open(DREAME({ floor_map: FLOOR_MAP }), home());
  loadAll(400, 300);
  const html = svgNode() ? svgNode().innerHTML : "";
  const m = /data-robot-picture="1"[^>]*width="400" height="300"[^>]*transform="matrix\(([^)]*)\)"/.exec(html);
  const [a, b, c, d, e, f] = m ? m[1].split(" ").map(Number) : [];
  const at = (x, y) => [a * x + c * y + e, b * x + d * y + f];
  const [wx, wy] = m ? at(220, 320) : [NaN, NaN];
  check("map-both-fit", m && Math.abs(wx - 5) < 1e-6 && Math.abs(wy - 4) < 1e-6, { m: m && m[1], wx, wy });
  check("map-both-fit", html.includes('points="1,4 5,4 5,9 1,9"'), "the room at its own place");
  // The picture's corner (0, 0) is robot point (-5000, -10000): world (21, -7), inside the drawing's frame.
  const vb = /viewBox="([^"]*)"/.exec(html)[1].split(" ").map(Number);
  check("map-both-fit", vb[0] + vb[2] >= 21 && vb[1] <= -7, vb);
  RC.closeRobovacCard();
}

// The robot's name off its settings' names where the device's name is not on the page and the robot's own name is
// doubled ("P10 Pro Ultra  P10 Pro Ultra", as an integration named the owner's): the words they all start with.
{
  const ha = home();
  delete ha.devices;
  ha.states["vacuum.mova_p10"] = state("docked", { friendly_name: `${P}  ${P}` });
  const names = O.ownSettings(ha, "vacuum.mova_p10").map(x => x.name);
  check("settings-names", names.includes("Volume") && names.includes("Cleaning mode") && names.includes("DND start")
    && !names.some(n => n.startsWith("MOVA") || n.startsWith("P10")), names);
}

// The robot's own settings: its device's settings, open (the owner never found them folded, 2026-11-30), grouped, its
// name without the robot's; folded by hand, folded until opened again.
{
  localStorage.clear();
  const hass = await open(DREAME(), home());
  const head = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "own-settings");
  check("settings-list", head && head.textContent === "▾ The robot's own settings (7)" && head.getAttribute("aria-expanded") === "true", head && head.textContent);
  check("settings-list", all(sheet(), "div").some(d => d.getAttribute("data-entity")), "open");
  await press(head);
  check("settings-list", head.textContent === "▸ The robot's own settings (7)" && head.getAttribute("aria-expanded") === "false"
    && !all(sheet(), "div").some(d => d.getAttribute("data-entity")), "folded by hand");
  await press(btn("Dock"));
  const head2 = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "own-settings");
  check("settings-list", head2 && head2.getAttribute("aria-expanded") === "false" && !all(sheet(), "div").some(d => d.getAttribute("data-entity")),
    "stays folded as the card is drawn again");
  await press(head2);
  const rows = all(sheet(), "div").filter(d => d.getAttribute("data-entity"));
  const ids = rows.map(r => r.getAttribute("data-entity"));
  check("settings-list", ids.join() === ["select.mova_p10_cleaning_mode", "select.mova_p10_suction_level", "number.mova_p10_volume",
    "switch.mova_p10_dnd", "time.mova_p10_dnd_start", "button.mova_p10_reset_main_brush", "button.mova_p10_start_fast_mapping"].join(), ids);
  const text = sheet().textContent;
  check("settings-list", ["Cleaning", "Sound", "Do not disturb", "Maintenance", "Other"].every(w => text.includes(w))
    && text.includes("Cleaning mode") && text.includes("DND start") && !text.includes(P + " Volume") && !text.includes("Child lock")
    && !text.includes("Hidden thing") && !text.includes("Battery") && !text.includes("Hall lamp"), text);
  // The state as Home Assistant has it: the volume at 0, the mode as it is; nothing sent by drawing it.
  const vol = all(rows[2], "input")[0], mode = all(rows[0], "select")[0];
  check("settings-list", vol.type === "number" && vol.min === "0" && vol.max === "100" && vol.step === "1" && vol.value === "0"
    && mode.value === "sweeping_and_mopping" && hass.services.length === 0, { vol: [vol.type, vol.min, vol.max, vol.value], mode: mode.value });
  // Opened, it stays open as the card is drawn again; a state changed in Home Assistant shows.
  hass.states["switch.mova_p10_dnd"] = state("off", { friendly_name: `${P} DND` });
  await press(btn("Dock"));
  const sw = all(all(sheet(), "div").find(d => d.getAttribute("data-entity") === "switch.mova_p10_dnd"), "button")[0];
  check("settings-list", sw && sw.textContent === "Off" && sw.getAttribute("aria-checked") === "false", sw && sw.textContent);
  RC.closeRobovacCard();
}

// Both at a real camera's scale (16.7 mm a pixel) and a link turned 0.2 rad: the picture's matrix is written at full
// precision (3 decimals moved a far corner by half a metre; review 2026-11-30).
{
  localStorage.setItem(O.VIEW_KEY, "both"); images.length = 0;
  const S = 16.7, th = 0.2, c = Math.cos(th), s = Math.sin(th);
  const fine = [{ vacuum: { x: 0, y: 0 }, map: { x: 100, y: 200 } }, { vacuum: { x: 1000, y: 0 }, map: { x: 100 + 1000 / S, y: 200 } },
    { vacuum: { x: 0, y: 1000 }, map: { x: 100, y: 200 + 1000 / S } }];
  const toM = [c / 1000, -s / 1000, 3, s / 1000, c / 1000, -2];
  await open(DREAME({ floor_map: { ...FLOOR_MAP, to_m: toM } }), home({ cal: fine }));
  loadAll(1024, 768);
  const html = svgNode() ? svgNode().innerHTML : "";
  const m = /data-robot-picture="1"[^>]*transform="matrix\(([^)]*)\)"/.exec(html);
  const [a, b, cc, d, e, f] = m ? m[1].split(" ").map(Number) : [];
  // The far corner (1024, 768): robot point ((1024 - 100) * S, (768 - 200) * S), then the link.
  const rx = (1024 - 100) * S, ry = (768 - 200) * S;
  const want = [toM[0] * rx + toM[1] * ry + toM[2], toM[3] * rx + toM[4] * ry + toM[5]];
  const got = m ? [a * 1024 + cc * 768 + e, b * 1024 + d * 768 + f] : [NaN, NaN];
  check("map-both-fit", Math.hypot(got[0] - want[0], got[1] - want[1]) < 0.005, { got, want });
  RC.closeRobovacCard();
}

// Each control calls its service with its data; a resetting button asks first.
{
  const hass = await open(DREAME(), home());
  const row = (eid) => all(sheet(), "div").find(d => d.getAttribute("data-entity") === eid);
  const suction = all(row("select.mova_p10_suction_level"), "select")[0];
  suction.value = "strong"; await fire(suction, "change");
  await press(all(row("switch.mova_p10_dnd"), "button")[0]);
  const vol = all(row("number.mova_p10_volume"), "input")[0];
  // A number is sent by Set only: typing (or a stray tap) sends nothing.
  vol.value = "35"; await fire(vol, "change");
  const before = hass.services.length;
  await press(all(row("number.mova_p10_volume"), "button")[0]);
  check("settings-calls", hass.services.length === before + 1, hass.services.length - before);
  const at = all(row("time.mova_p10_dnd_start"), "input")[0];
  at.value = "23:30"; await fire(at, "change");
  await press(all(row("button.mova_p10_start_fast_mapping"), "button")[0]);
  const want = [
    { domain: "select", service: "select_option", data: { entity_id: "select.mova_p10_suction_level", option: "strong" } },
    { domain: "switch", service: "turn_off", data: { entity_id: "switch.mova_p10_dnd" } },
    { domain: "number", service: "set_value", data: { entity_id: "number.mova_p10_volume", value: 35 } },
    { domain: "time", service: "set_value", data: { entity_id: "time.mova_p10_dnd_start", time: "23:30:00" } },
    { domain: "button", service: "press", data: { entity_id: "button.mova_p10_start_fast_mapping" } },
  ];
  check("settings-calls", JSON.stringify(hass.services) === JSON.stringify(want), hass.services);
  // A button that resets: asked first; No sends nothing, Yes presses it.
  const asked = [];
  globalThis.confirm = (q) => { asked.push(q); return false; };
  await press(all(row("button.mova_p10_reset_main_brush"), "button")[0]);
  check("settings-calls", asked.length === 1 && asked[0] === "Reset main brush: this resets or deletes something on the robot. Go ahead?"
    && hass.services.length === want.length, { asked, n: hass.services.length });
  globalThis.confirm = () => true;
  await press(all(row("button.mova_p10_reset_main_brush"), "button")[0]);
  check("settings-calls", JSON.stringify(hass.services.at(-1)) === JSON.stringify({ domain: "button", service: "press", data: { entity_id: "button.mova_p10_reset_main_brush" } }), hass.services.at(-1));
  // A robot with no such entities (no registry on the page): no section at all.
  RC.closeRobovacCard();
  await open(DREAME(), { states: home().states });
  check("settings-calls", !all(sheet(), "button").some(b => b.getAttribute("data-robovac") === "own-settings"), "none");
  RC.closeRobovacCard();
}

// Its words in German.
{
  localStorage.clear();
  const lang = await I.useLanguage({ language: "de", locale: { language: "de" } }, ["aboard2", "robot"]);
  await open(DREAME({ floor_map: FLOOR_MAP }), home());
  const text = sheet().textContent;
  check("german", lang === "de" && text.includes("Die Karte des Roboters") && btn("Roboter") && btn("Haus") && btn("Beides")
    && text.includes("Die eigenen Einstellungen des Roboters (7)") && text.includes("Nicht stören") && text.includes("Wartung"), text);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en", locale: { language: "en" } }, ["aboard2", "robot"]);
}

// The robot's map drawn from its own map data where its camera serves it (the owner, 2026-11-30: "why on earth would
// you cover over so much of the map with this junk"): Robot has its rooms, walls, dock and small names, never the
// picture; Both has its floor and walls under the house's rooms, with the house's names only.
{
  localStorage.clear(); images.length = 0;
  const runs = (y0, y1, x, n) => { const o = []; for (let y = y0; y <= y1; y++) o.push(x, y, n); return o; };
  const DATA = { size: [-1000, -1000, 0, 0, 40, 30, 50, 0, [0, 0, 0, 0], null],
    data: { 1: runs(5, 20, 5, 25), 255: [...runs(4, 4, 4, 27), ...runs(21, 21, 4, 27)] },
    segments: [[1, 100, 0, 0, btoa("Robot den")]], charger_position: [0, 0, 90], robot_position: [200, 100, 0] };
  const asked = [];
  const ha = { ...home(), fetchWithAuth: async (path) => { asked.push(path); return { ok: true, json: async () => DATA }; } };
  localStorage.setItem(O.VIEW_KEY, "robot");
  await open(DREAME({ floor_map: FLOOR_MAP }), ha);
  await tick(); await tick();
  const robot = svgNode() ? svgNode().innerHTML : "";
  check("map-data", asked[0] === "/api/camera_map_data_proxy/camera.mova_p10_map" && robot.includes('data-room="1"')
    && robot.includes('data-walls="1"') && robot.includes(">Robot den<") && robot.includes("data-dock") && robot.includes("data-robot-now")
    && all(sheet(), "img").length === 0, { asked, robot: robot.slice(0, 300) });
  await press(btn("Both"));
  await tick(); await tick();
  const both = svgNode() ? svgNode().innerHTML : "";
  check("map-data", both.includes("data-robot-map-data") && !both.includes("data-robot-picture") && both.includes(">Kitchen<")
    && !both.includes(">Robot den<"), both.slice(0, 400));
  RC.closeRobovacCard();
  // Not map data (another integration's answer): the picture, as ever.
  check("map-data", L2.parseMapData({ size: [1, 2], data: {} }) === null && L2.parseMapData({ nope: 1 }) === null, "not map data");
}

console.log(JSON.stringify({ cases, failures }));
