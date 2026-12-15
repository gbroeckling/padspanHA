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
  check("map-robot", text.includes("The robovac's map") && text.includes("Reading the robovac's map…"), text);
  check("map-robot", !btn("House") && !btn("Both") && !btn("Robovac"), "one view: no switch");
  check("map-robot", images.length === 1 && images[0].src === PIC + "&ps=" + Math.floor(now / O.MAP_EVERY_MS), images.map(i => i.src));
  loadAll(400, 300);
  const img = pictures()[0];
  check("map-robot", img && img.src.startsWith(PIC + "&ps=") && img.alt === "The robovac's map", img && img.src);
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
  // (Its map data left out: with it, Robot and Both are drawn, map-rest below.)
  await open({ ...FIX("status_rest"), map_data: undefined }, home());
  text = sheet().textContent;
  check("map-none", text.includes("The robovac's map shows here for a robovac through Home Assistant with a map camera, or once its map is linked onto a floor.")
    && images.length === 0, text);
  RC.closeRobovacCard();
}

// Robot / House / Both: which are offered when, the pick kept per browser.
{
  localStorage.clear(); images.length = 0;
  // Linked onto a floor, with no camera: House alone, drawn at once (no switch).
  await open(DREAME({ floor_map: FLOOR_MAP }), home({ camera: false }));
  let svg = svgNode();
  check("map-views", !btn("Robovac") && !btn("Both") && !btn("House") && svg && svg.innerHTML.includes(">Kitchen<") && svg.innerHTML.includes(">Den<")
    && svg.innerHTML.includes('data-robot-now="1" cx="3" cy="6"') && !svg.innerHTML.includes("data-robot-picture"), svg && svg.innerHTML);
  RC.closeRobovacCard();
  // A camera whose points can't line it up (a map not loaded yet: every point on one pixel): Robot and House only.
  const flat = CAL.map(p => ({ ...p, map: { x: 5, y: 5 } }));
  await open(DREAME({ floor_map: FLOOR_MAP }), home({ cal: flat }));
  check("map-views", btn("Robovac") && btn("House") && !btn("Both"), all(sheet(), "button").map(b => b.textContent));
  RC.closeRobovacCard();
  // All three: Robot first; House drawn and remembered; Both drawn once its picture has loaded.
  images.length = 0;
  await open(DREAME({ floor_map: FLOOR_MAP }), home());
  check("map-views", btn("Robovac") && btn("House") && btn("Both") && btn("Robovac").getAttribute("aria-pressed") === "true", "three, Robot first");
  check("map-views", sheet().textContent.includes("Reading the robovac's map…") && !svgNode(), "Robot: its picture");
  await press(btn("House"));
  check("map-views", localStorage.getItem(O.VIEW_KEY) === "house" && btn("House").getAttribute("aria-pressed") === "true"
    && svgNode() && !svgNode().innerHTML.includes("data-robot-picture") && pictures().length === 0, localStorage.getItem(O.VIEW_KEY));
  await press(btn("Both"));
  check("map-views", localStorage.getItem(O.VIEW_KEY) === "both" && sheet().textContent.includes("Reading the robovac's map…"), sheet().textContent);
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

// The robot's own settings: its device's settings, open (the owner never found them folded, 2026-11-30), its name
// without the robot's; inside, a button per group with its count and nothing else until one is picked (2026-12-01: "the
// list below the map is too long"); the pick kept per browser; folded by hand, folded until opened again.
const rowsNow = () => all(sheet(), "div").filter(d => d.getAttribute("data-entity"));
const groupBtn = (g) => all(sheet(), "button").find(b => b.getAttribute("data-group") === g);
{
  localStorage.clear();
  const hass = await open(DREAME(), home());
  const head = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "own-settings");
  check("settings-list", head && head.textContent === "▾ The robovac's own settings (7)" && head.getAttribute("aria-expanded") === "true", head && head.textContent);
  const chips = all(sheet(), "button").filter(b => b.getAttribute("data-group"));
  // Cleaning mode leads Mopping (2026-12-08), not under Cleaning settings.
  check("settings-list", chips.map(b => b.textContent).join() === ["Cleaning settings · 1", "Mopping · 1", "Sound · 1", "Do not disturb · 2", "Maintenance · 1",
    "Map · 1"].join() && chips.every(b => b.getAttribute("aria-pressed") === "false") && rowsNow().length === 0, chips.map(b => b.textContent));
  await press(groupBtn("dnd"));
  check("settings-list", rowsNow().map(r => r.getAttribute("data-entity")).join() === "switch.mova_p10_dnd,time.mova_p10_dnd_start"
    && groupBtn("dnd").getAttribute("aria-pressed") === "true" && localStorage.getItem(O.GROUP_KEY) === "dnd", rowsNow().map(r => r.getAttribute("data-entity")));
  // Picked again: closed, the pick forgotten.
  await press(groupBtn("dnd"));
  check("settings-list", rowsNow().length === 0 && !localStorage.getItem(O.GROUP_KEY), "closed");
  await press(groupBtn("clean"));
  // Folded by hand, folded as the card is drawn again; opened, the group picked before.
  await press(head);
  check("settings-list", head.textContent === "▸ The robovac's own settings (7)" && head.getAttribute("aria-expanded") === "false"
    && rowsNow().length === 0 && !groupBtn("clean"), "folded by hand");
  await press(btn("Dock"));
  const head2 = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "own-settings");
  check("settings-list", head2 && head2.getAttribute("aria-expanded") === "false" && rowsNow().length === 0, "stays folded as the card is drawn again");
  await press(head2);
  check("settings-list", rowsNow().map(r => r.getAttribute("data-entity")).join() === "select.mova_p10_suction_level",
    rowsNow().map(r => r.getAttribute("data-entity")));
  await press(groupBtn("mop"));
  check("settings-list", rowsNow().map(r => r.getAttribute("data-entity")).join() === "select.mova_p10_cleaning_mode",
    rowsNow().map(r => r.getAttribute("data-entity")));
  const text = sheet().textContent;
  check("settings-list", text.includes("Cleaning mode") && !text.includes(P + " Volume") && !text.includes("Child lock")
    && !text.includes("Hidden thing") && !text.includes("Battery") && !text.includes("Hall lamp"), text);
  // The state as Home Assistant has it: the mode as it is, each option in words; nothing sent by drawing it.
  const mode = all(rowsNow()[0], "select")[0];
  check("settings-list", mode.value === "sweeping_and_mopping" && hass.services.length === 0, mode.value);
  check("settings-list", all(mode, "option").map(o => `${o.value}=${o.textContent}`).join() === "sweeping=Sweeping,mopping=Mopping,sweeping_and_mopping=Sweeping and mopping",
    all(mode, "option").map(o => `${o.value}=${o.textContent}`));
  await press(groupBtn("sound"));
  const vol = all(rowsNow()[0], "input")[0];
  check("settings-list", vol.type === "number" && vol.min === "0" && vol.max === "100" && vol.step === "1" && vol.value === "0", [vol.type, vol.min, vol.max, vol.value]);
  // Opened, it stays open as the card is drawn again; a state changed in Home Assistant shows.
  await press(groupBtn("dnd"));
  hass.states["switch.mova_p10_dnd"] = state("off", { friendly_name: `${P} DND` });
  await press(btn("Dock"));
  const sw = all(rowsNow().find(d => d.getAttribute("data-entity") === "switch.mova_p10_dnd"), "button")[0];
  check("settings-list", sw && sw.textContent === "Off" && sw.getAttribute("aria-checked") === "false", sw && sw.textContent);
  RC.closeRobovacCard();
  localStorage.clear();
}

// Every integration's settings in the right group, by whole words in the translation key (English in every language),
// the entity id without the robot's name and the name; a room's under the robot's name for the room; what changes the
// robot's map or its rooms' names off a wall.
{
  const groupOf = (ha, vac) => Object.fromEntries(O.ownSettings(ha, vac).map(x => [x.eid, x.group]));
  const mk = (dev, vac, rows) => {
    const h = { devices: { d: dev }, entities: { [vac]: { device_id: "d" } }, states: { [vac]: state("docked", { friendly_name: dev.name }) } };
    for (const [eid, tk, name, st, attrs] of rows) {
      h.entities[eid] = { device_id: "d", ...(tk ? { translation_key: tk } : {}) };
      h.states[eid] = state(st || "x", { friendly_name: `${dev.name} ${name}`, ...(attrs || {}) });
    }
    return h;
  };
  // The owner's P10 (Tasshack dreame_vacuum): water volume is mopping, the station's own in Dock & station, a room's
  // settings under its name, Start fast mapping in Map.
  const p10 = mk({ name: "P10 Pro Ultra" }, "vacuum.p10_pro_ultra", [
    ["select.p10_pro_ultra_water_volume", "water_volume", "Water Volume"],
    ["number.p10_pro_ultra_volume", "volume", "Volume", "0"],
    ["switch.p10_pro_ultra_auto_drying", "auto_drying", "Auto Drying", "on"],
    ["select.p10_pro_ultra_washing_mode", "washing_mode", "Mop Washing Mode"],
    ["switch.p10_pro_ultra_self_clean", "self_clean", "Self-Clean", "on"],
    ["select.p10_pro_ultra_suction_level", "suction_level", "Suction Level"],
    ["switch.p10_pro_ultra_ai_pet_detection", "ai_pet_detection", "Pet Detection", "on"],
    ["switch.p10_pro_ultra_mopping_under_furnitures", "mopping_under_furnitures", "Mopping Under Furnitures", "on"],
    ["button.p10_pro_ultra_start_fast_mapping", "start_fast_mapping", "Start Fast Mapping", "unknown"],
    ["button.p10_pro_ultra_reset_main_brush", "reset_main_brush", "Reset Main Brush", "unknown"],
    ["select.p10_pro_ultra_room_1_name", "name", "Room 1 Name", "Laundry", { options: ["Laundry", "Kitchen"] }],
    ["select.p10_pro_ultra_room_1_order", "order", "Order Laundry", "1", { options: ["1", "2"] }],
    ["select.p10_pro_ultra_room_1_floor_material", "floor_material", "Floor Material Laundry", "tile", { options: ["tile"] }],
    ["switch.p10_pro_ultra_child_lock", "child_lock", "Child Lock", "off"],
  ]);
  const g = groupOf(p10, "vacuum.p10_pro_ultra");
  check("settings-groups", g["select.p10_pro_ultra_water_volume"] === "mop" && g["number.p10_pro_ultra_volume"] === "sound"
    && g["switch.p10_pro_ultra_auto_drying"] === "dock" && g["select.p10_pro_ultra_washing_mode"] === "dock" && g["switch.p10_pro_ultra_self_clean"] === "dock"
    && g["select.p10_pro_ultra_suction_level"] === "clean" && g["switch.p10_pro_ultra_ai_pet_detection"] === "obstacle"
    && g["switch.p10_pro_ultra_mopping_under_furnitures"] === "mop" && g["button.p10_pro_ultra_start_fast_mapping"] === "map"
    && g["button.p10_pro_ultra_reset_main_brush"] === "care" && g["select.p10_pro_ultra_room_1_order"] === "rooms"
    && g["switch.p10_pro_ultra_child_lock"] === "other", g);
  const rooms = O.ownSettings(p10, "vacuum.p10_pro_ultra").filter(x => x.group === "rooms");
  check("settings-groups", rooms.every(x => x.room === 1 && x.roomName === "Laundry")
    && rooms.filter(x => x.setup).map(x => x.eid).join() === "select.p10_pro_ultra_room_1_name", rooms.map(x => [x.eid, x.roomName, x.setup]));
  // Valetudo over MQTT, its robot named at random ("ModernQuietHedgehog": "quiet" is no Do not disturb), no translation keys.
  const val = mk({ name: "Valetudo ModernQuietHedgehog" }, "vacuum.valetudo_modernquiethedgehog", [
    ["select.valetudo_modernquiethedgehog_fan", "", "Fan"], ["select.valetudo_modernquiethedgehog_water", "", "Water"],
    ["select.valetudo_modernquiethedgehog_mode", "", "Mode"], ["number.valetudo_modernquiethedgehog_speaker_volume", "", "Speaker volume", "50"],
    ["switch.valetudo_modernquiethedgehog_lock_keys", "", "Lock keys", "off"],
    ["button.valetudo_modernquiethedgehog_reset_main_brush_consumable", "", "Reset Main Brush Consumable", "unknown"],
  ]);
  const v = groupOf(val, "vacuum.valetudo_modernquiethedgehog");
  check("settings-groups", v["select.valetudo_modernquiethedgehog_fan"] === "clean" && v["select.valetudo_modernquiethedgehog_water"] === "mop"
    && v["select.valetudo_modernquiethedgehog_mode"] === "clean" && v["number.valetudo_modernquiethedgehog_speaker_volume"] === "sound"
    && v["switch.valetudo_modernquiethedgehog_lock_keys"] === "other" && v["button.valetudo_modernquiethedgehog_reset_main_brush_consumable"] === "care", v);
  // Roborock in German: Home Assistant writes the entity ids and names in German; the translation keys stay English, so
  // its selected map is still Map (off a wall, asked first).
  const rr = mk({ name: "Roborock S7" }, "vacuum.roborock_s7", [
    ["select.roborock_s7_wischintensitat", "mop_intensity", "Wischintensität"],
    ["select.roborock_s7_ausgewahlte_karte", "selected_map", "Ausgewählte Karte"],
    ["switch.roborock_s7_nicht_storen", "dnd_switch", "Nicht stören", "on"],
    ["number.roborock_s7_lautstarke", "volume", "Lautstärke", "30"],
  ]);
  const r = groupOf(rr, "vacuum.roborock_s7");
  const pick = O.ownSettings(rr, "vacuum.roborock_s7").find(x => x.eid === "select.roborock_s7_ausgewahlte_karte");
  check("settings-groups", r["select.roborock_s7_wischintensitat"] === "mop" && r["select.roborock_s7_ausgewahlte_karte"] === "map"
    && r["switch.roborock_s7_nicht_storen"] === "dnd" && r["number.roborock_s7_lautstarke"] === "sound" && pick.setup && pick.mapPick, r);
  // A robot named "Robot Mop": its name puts nothing in Mopping.
  const rm = mk({ name: "Robot Mop" }, "vacuum.robot_mop", [["number.robot_mop_volume", "volume", "Volume", "1"], ["switch.robot_mop_child_lock", "child_lock", "Child lock", "off"]]);
  const m = groupOf(rm, "vacuum.robot_mop");
  check("settings-groups", m["number.robot_mop_volume"] === "sound" && m["switch.robot_mop_child_lock"] === "other", m);
  // Ecovacs: water amount is mopping, auto-empty the station, the active map Map.
  const ec = mk({ name: "Deebot" }, "vacuum.deebot", [["select.deebot_water_amount", "water_amount", "Water flow level"],
    ["switch.deebot_auto_empty", "auto_empty", "Auto-empty station", "on"], ["select.deebot_active_map", "active_map", "Active map"]]);
  const e = groupOf(ec, "vacuum.deebot");
  check("settings-groups", e["select.deebot_water_amount"] === "mop" && e["switch.deebot_auto_empty"] === "dock" && e["select.deebot_active_map"] === "map", e);
  // On a wall: no Map, and a room's name and visibility gone from Rooms (setup stays off a wall).
  localStorage.clear();
  const hass = fakeHass(DREAME({ driver: { ...FIX("status_dreame").driver, entity_id: "vacuum.p10_pro_ultra" } }), p10);
  RC.openRobovacCard({ hass, kiosk: true, toast: () => {} }, { lines: [] });
  await tick(); await tick();
  check("settings-groups", !groupBtn("map") && groupBtn("rooms") && groupBtn("rooms").textContent === "Rooms · 2", groupBtn("rooms") && groupBtn("rooms").textContent);
  await press(groupBtn("rooms"));
  const said = rowsNow().map(r => r.firstChild && r.firstChild.textContent);
  check("settings-groups", sheet().textContent.includes("Laundry") && said.join() === "Floor Material,Order", said);
  RC.closeRobovacCard();
  localStorage.clear();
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

// Each control calls its service with its data; a resetting button asks first, and so does what changes the robot's map.
{
  localStorage.clear();
  const hass = await open(DREAME(), home());
  const row = (eid) => all(sheet(), "div").find(d => d.getAttribute("data-entity") === eid);
  await press(groupBtn("clean"));
  const suction = all(row("select.mova_p10_suction_level"), "select")[0];
  suction.value = "strong"; await fire(suction, "change");
  await press(groupBtn("dnd"));
  await press(all(row("switch.mova_p10_dnd"), "button")[0]);
  const at = all(row("time.mova_p10_dnd_start"), "input")[0];
  at.value = "23:30"; await fire(at, "change");
  await press(groupBtn("sound"));
  const vol = all(row("number.mova_p10_volume"), "input")[0];
  // A number is sent by Set only: typing (or a stray tap) sends nothing.
  vol.value = "35"; await fire(vol, "change");
  const before = hass.services.length;
  await press(all(row("number.mova_p10_volume"), "button")[0]);
  check("settings-calls", hass.services.length === before + 1, hass.services.length - before);
  const want = [
    { domain: "select", service: "select_option", data: { entity_id: "select.mova_p10_suction_level", option: "strong" } },
    { domain: "switch", service: "turn_off", data: { entity_id: "switch.mova_p10_dnd" } },
    { domain: "time", service: "set_value", data: { entity_id: "time.mova_p10_dnd_start", time: "23:30:00" } },
    { domain: "number", service: "set_value", data: { entity_id: "number.mova_p10_volume", value: 35 } },
  ];
  check("settings-calls", JSON.stringify(hass.services) === JSON.stringify(want), hass.services);
  // A button that resets: asked first; No sends nothing, Yes presses it.
  const asked = [];
  globalThis.confirm = (q) => { asked.push(q); return false; };
  await press(groupBtn("care"));
  await press(all(row("button.mova_p10_reset_main_brush"), "button")[0]);
  check("settings-calls", asked.length === 1 && asked[0] === "Reset main brush: this resets or deletes something on the robovac. Go ahead?"
    && hass.services.length === want.length, { asked, n: hass.services.length });
  // Start fast mapping skips what Map this floor checks first (the robot charging on its dock, its battery): asked too.
  await press(groupBtn("map"));
  await press(all(row("button.mova_p10_start_fast_mapping"), "button")[0]);
  check("settings-calls", asked.length === 2 && asked[1] === "Start fast mapping: the robovac starts mapping now, without the checks Map this floor makes first (the robovac charging on its dock, with enough battery). Go ahead?"
    && hass.services.length === want.length, { asked, n: hass.services.length });
  globalThis.confirm = () => true;
  await press(all(row("button.mova_p10_start_fast_mapping"), "button")[0]);
  check("settings-calls", JSON.stringify(hass.services.at(-1)) === JSON.stringify({ domain: "button", service: "press", data: { entity_id: "button.mova_p10_start_fast_mapping" } }), hass.services.at(-1));
  await press(groupBtn("care"));
  await press(all(row("button.mova_p10_reset_main_brush"), "button")[0]);
  check("settings-calls", JSON.stringify(hass.services.at(-1)) === JSON.stringify({ domain: "button", service: "press", data: { entity_id: "button.mova_p10_reset_main_brush" } }), hass.services.at(-1));
  // A robot with no such entities (no registry on the page): no section at all.
  RC.closeRobovacCard();
  await open(DREAME(), { states: home().states });
  check("settings-calls", !all(sheet(), "button").some(b => b.getAttribute("data-robovac") === "own-settings"), "none");
  RC.closeRobovacCard();
  localStorage.clear();
}

// The vacuum-or-mop chips at the top of the card (robovac_mode.js; the owner, 2026-12-08: "Make the card modes far
// more clear, and move basic mop to the top of the card"): the robot's Cleaning mode as Vacuum, Mop and Vacuum + mop,
// the one it is set to filled with a ✓, before the robot's map and its settings; a press on another sets the robot's own
// select through Home Assistant, nothing on the one picked; none where the robot has no such setting. And in Mopping,
// that setting first, before Mop extend.
{
  localStorage.clear();
  const M = await import(pathToFileURL(join(WWW, "views", "robovac_mode.js")).href);
  const ha = home();
  ha.entities["switch.mova_p10_mop_extend"] = ent("d1");
  ha.states["switch.mova_p10_mop_extend"] = state("on", { friendly_name: `${P} Mop extend` });
  const hass = await open(DREAME(), ha);
  const box = all(sheet(), "div").find(d => d.getAttribute("data-robot-mode"));
  const chips = box ? all(box, "button") : [];
  check("mode", box && box.getAttribute("data-robot-mode") === "select.mova_p10_cleaning_mode"
    && chips.map(b => b.textContent).join() === "Vacuum,Mop,✓ Vacuum + mop"
    && chips.map(b => b.getAttribute("aria-checked")).join() === "false,false,true" && box.textContent.startsWith("Cleaning mode"),
    chips.map(b => b.textContent));
  // At the top: after the robot's buttons (Dock), before its map and its own settings.
  const text = sheet().textContent;
  check("mode", text.indexOf("Dock") < text.indexOf("Cleaning mode") && text.indexOf("Cleaning mode") < text.indexOf("The robovac's map")
    && text.indexOf("Cleaning mode") < text.indexOf("The robovac's own settings"), text.slice(0, 300));
  // The one picked sends nothing; Mop sets the robot's own select to its own option.
  await press(chips[2]);
  check("mode", hass.services.length === 0, hass.services);
  await press(chips[1]);
  check("mode", JSON.stringify(hass.services) === JSON.stringify([{ domain: "select", service: "select_option",
    data: { entity_id: "select.mova_p10_cleaning_mode", option: "mopping" } }]), hass.services);
  // Home Assistant says mopping: Mop is the one filled.
  hass.states["select.mova_p10_cleaning_mode"] = state("mopping", hass.states["select.mova_p10_cleaning_mode"].attributes);
  await press(btn("Dock"));
  const box2 = all(sheet(), "div").find(d => d.getAttribute("data-robot-mode"));
  check("mode", all(box2, "button").map(b => b.textContent).join() === "Vacuum,✓ Mop,Vacuum + mop", all(box2, "button").map(b => b.textContent));
  // Mopping: Cleaning mode first, then Mop extend.
  const mop = O.ownSettings(hass, "vacuum.mova_p10").filter(x => x.group === "mop").map(x => x.eid);
  check("mode", mop.join() === "select.mova_p10_cleaning_mode,switch.mova_p10_mop_extend", mop);
  RC.closeRobovacCard();
  // No such setting: no chips.
  const bare = home();
  delete bare.entities["select.mova_p10_cleaning_mode"]; delete bare.states["select.mova_p10_cleaning_mode"];
  await open(DREAME(), bare);
  check("mode", !all(sheet(), "div").some(d => d.getAttribute("data-robot-mode")), "none");
  RC.closeRobovacCard();

  // Which setting, on each kind of robot: Tasshack's Cleaning mode (not Carpet cleaning, CleanGenius mode or a room's),
  // Ecovacs' work mode (mop_after_vacuum apart from vacuum_and_mop), Valetudo's operation mode; none unavailable,
  // on another device, or with only one of vacuum and mop.
  const one = (rows) => {
    const h = { entities: { "vacuum.r": { device_id: "d" } }, states: { "vacuum.r": state("docked") } };
    for (const [eid, tk, st, options, dev] of rows) { h.entities[eid] = { device_id: dev || "d", translation_key: tk }; h.states[eid] = state(st, { options }); }
    return M.modeOf(h, "vacuum.r");
  };
  const dreame = one([
    ["select.r_carpet_cleaning", "carpet_cleaning", "adaptation", ["avoidance", "adaptation", "vacuum_and_mop", "ignore"]],
    ["select.r_cleangenius_mode", "cleangenius_mode", "vacuum_and_mop", ["vacuum_and_mop", "mop_after_vacuum"]],
    ["select.r_room_4_cleaning_mode", "cleaning_mode", "mopping", ["sweeping", "mopping", "sweeping_and_mopping"]],
    ["select.r_cleaning_mode", "cleaning_mode", "sweeping", ["sweeping", "mopping", "sweeping_and_mopping"]],
  ]);
  check("mode", dreame && dreame.eid === "select.r_cleaning_mode" && dreame.now === "vacuum"
    && JSON.stringify(dreame.opts) === JSON.stringify({ vacuum: "sweeping", mop: "mopping", both: "sweeping_and_mopping" }), dreame);
  const ecovacs = one([["select.r_work_mode", "work_mode", "mop_after_vacuum", ["vacuum", "mop", "mop_after_vacuum", "vacuum_and_mop"]]]);
  check("mode", ecovacs && ecovacs.opts.both === "vacuum_and_mop" && ecovacs.opts.then === "mop_after_vacuum" && ecovacs.now === "then", ecovacs);
  // His P10 Pro Ultra on its dock (2026-12-12): vacuum first, then mop, is offered beside both at once, and a press on it
  // sets that option. Cleaning, the robot leaves it out: no chip for it then.
  const p10 = one([["select.r_cleaning_mode", "cleaning_mode", "mopping", ["sweeping", "mopping", "sweeping_and_mopping", "mopping_after_sweeping"]]]);
  const said = [], mkEl = (tag, style, text) => { const e = document.createElement(tag); if (style) e.setAttribute("style", style); if (text) e.textContent = text; return e; };
  const p10row = M.modeRow(mkEl, {}, p10, (kind) => said.push(kind));
  check("mode", all(p10row, "button").map(b => b.textContent).join("|") === "Vacuum|✓ Mop|Vacuum, then mop|Both at once"
    && all(p10row, "button").map(b => b.title).join() === "sweeping,mopping,mopping_after_sweeping,sweeping_and_mopping", all(p10row, "button").map(b => b.textContent));
  await press(all(p10row, "button")[2]);
  const sent = [];
  await M.pickMode({ callService: async (...a) => { sent.push(a); } }, p10, said[0]);
  check("mode", JSON.stringify(sent) === JSON.stringify([["select", "select_option", { entity_id: "select.r_cleaning_mode", option: "mopping_after_sweeping" }]]), sent);
  const valetudo = one([["select.r_operation_mode", "", "mop", ["vacuum", "mop", "vacuum_and_mop"]]]);
  check("mode", valetudo && valetudo.now === "mop", valetudo);
  check("mode", one([["select.r_cleaning_mode", "cleaning_mode", "unavailable", ["sweeping", "mopping"]]]) === null
    && one([["select.r_cleaning_mode", "cleaning_mode", "sweeping", ["sweeping", "mopping"], "other"]]) === null
    && one([["select.r_suction", "suction_level", "quiet", ["quiet", "standard"]]]) === null
    && one([["select.r_mode", "", "vacuum", ["vacuum", "vacuum_and_mop"]]]) === null, "none");
  check("mode", ["sweeping", "Vacuuming", "mopping", "sweeping_and_mopping", "mop_after_vacuum", "Mopping after sweeping", "vacuum_then_mop",
    "Vacuum then Mop", "vacuum_before_mop", "standard"].map(M.kindOf).join() === "vacuum,vacuum,mop,both,then,then,then,then,then,", "kinds");
  // Mopped first, vacuumed after is no choice of ours.
  check("mode", ["sweeping_after_mopping", "mop_then_vacuum", "mop_before_vacuum"].map(M.kindOf).every(k => k === null), "mop first");
  // Options in words: Home Assistant's own where the page has it.
  check("mode", O.optionWords({ formatEntityState: (s, o) => (o === "mopping" ? "Wischen" : "") }, {}, "mopping") === "Wischen"
    && O.optionWords(null, null, "sweeping_and_mopping") === "Sweeping and mopping", "words");
  localStorage.clear();
}

// Its words in German.
{
  localStorage.clear();
  const lang = await I.useLanguage({ language: "de", locale: { language: "de" } }, ["aboard2", "robot"]);
  await open(DREAME({ floor_map: FLOOR_MAP }), home());
  const text = sheet().textContent;
  check("german", lang === "de" && text.includes("Die Karte des Saugroboters") && btn("Saugroboter") && btn("Haus") && btn("Beides")
    && text.includes("Die eigenen Einstellungen des Saugroboters (7)") && text.includes("Nicht stören · 2") && text.includes("Wartung · 1")
    && text.includes("Reinigung · 1") && text.includes("Wischen · 1") && text.includes("Karte · 1")
    && text.includes("Reinigungsmodus") && text.includes("Saugen") && text.includes("✓ Saugen + Wischen"), text);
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

// A robot running Valetudo at its address: its map data comes with the status (map_data: Valetudo's own pixels, y
// down, in its centimetres), so Robot and Both are drawn from it with no read of their own; its own settings from the
// vacuum entity the status names (own_entity).
{
  localStorage.clear(); images.length = 0;
  const runs = (y0, y1, x, n) => { const o = []; for (let y = y0; y <= y1; y++) o.push(x, y, n); return o; };
  const MD = { left: 0, top: 0, grid: 5, w: 40, h: 30, y_down: true, layers: { 3: runs(5, 20, 5, 25), 255: [...runs(4, 4, 4, 27), ...runs(21, 21, 4, 27)] },
    names: [{ x: 90, y: 60, name: "Valetudo den" }], dock: [10, 10], robot: [100, 50] };
  const asked = [];
  const ha = { ...home({ camera: false }), fetchWithAuth: async (path) => { asked.push(path); return { ok: false }; } };
  localStorage.setItem(O.VIEW_KEY, "robot");
  await open({ ...FIX("status_rest"), map_data: MD, own_entity: "vacuum.mova_p10", floor_map: { ...FLOOR_MAP, to_m: [0.01, 0, 0, 0, 0.01, 0] } }, ha);
  await tick(); await tick();
  const robot = svgNode() ? svgNode().innerHTML : "";
  check("map-rest", btn("Robovac") && btn("House") && btn("Both") && asked.length === 0 && robot.includes('data-walls="1"')
    && robot.includes(">Valetudo den<") && !robot.includes("matrix(1 0 0 -1") && robot.includes('data-robot-now="1" cx="20" cy="10"'),
    { asked, robot: robot.slice(0, 400) });
  await press(btn("Both"));
  const both = svgNode() ? svgNode().innerHTML : "";
  check("map-rest", both.includes("data-robot-map-data") && both.includes(">Kitchen<") && !both.includes(">Valetudo den<"), both.slice(0, 300));
  check("map-rest", all(sheet(), "button").some(b => b.getAttribute("data-robovac") === "own-settings"), "its own settings, from own_entity");
  RC.closeRobovacCard();
  // The polls without the rooms carry no map_data: the card keeps the one it has (review 2026-12-01: it went at the
  // next poll), and asks again with map once each MAP_EVERY_MS while Robot or Both shows.
  localStorage.setItem(O.VIEW_KEY, "robot");
  const { map_data: _gone, ...plain } = FIX("status_rest");
  const base = { ...plain, own_entity: "vacuum.mova_p10", floor_map: { ...FLOOR_MAP, to_m: [0.01, 0, 0, 0, 0.01, 0] } };
  const realNow = Date.now;
  let now = 2_000_000_000_000;
  Date.now = () => now;
  const asks = [];
  const hz = fakeHass(base, ha);
  hz.callWS = async (msg) => {
    hz.sent.push(msg);
    if (msg.type !== "padspan_ha/vacuum_robot_status") return { ok: true };
    asks.push(msg.rooms ? "rooms" : msg.map ? "map" : "plain");
    return msg.rooms || msg.map ? { ...base, map_data: MD } : base;
  };
  RC.openRobovacCard({ hass: hz, kiosk: false, toast: () => {} }, { lines: [] });
  await tick(); await tick();
  await press(btn("Dock"));
  const kept = svgNode() ? svgNode().innerHTML : "";
  check("map-rest", asks.includes("rooms") && asks.at(-1) === "plain" && kept.includes(">Valetudo den<") && btn("Robovac"), { asks, kept: kept.slice(0, 200) });
  now += O.MAP_EVERY_MS;
  await press(btn("Dock"));
  check("map-rest", asks.at(-1) === "map" && svgNode() && svgNode().innerHTML.includes(">Valetudo den<"), asks);
  // House shown: no map asked for.
  await press(btn("House"));
  now += O.MAP_EVERY_MS;
  await press(btn("Dock"));
  check("map-rest", asks.at(-1) === "plain", asks);
  Date.now = realNow;
  RC.closeRobovacCard();
  localStorage.clear();
}

// In 3D (2026-12-13): where the robot's map goes in Furnish, and the switch for its obstacle photos (each floor's
// colour), a tap setting the robot's own switch; without the switch, the pointer alone; without a linked map, nothing.
{
  localStorage.clear();
  const ha = home();
  ha.entities["switch.mova_p10_ai_obstacle_picture"] = ent("d1", { translation_key: "ai_obstacle_picture" });
  ha.states["switch.mova_p10_ai_obstacle_picture"] = state("off", { friendly_name: `${P} AI obstacle picture` });
  const hass = await open(DREAME(), ha);
  const box = all(sheet(), "div").find(d => d.getAttribute("data-robovac") === "in-3d");
  const sw = box ? all(box, "button").find(b => b.getAttribute("data-robovac") === "floor-photos") : null;
  check("in-3d", !!box && !!sw && sw.getAttribute("aria-checked") === "false" && box.textContent.includes("From the robovac's map"), box && box.textContent);
  const before = hass.services.length;
  await press(sw);
  check("in-3d", JSON.stringify(hass.services.slice(before)) === JSON.stringify([{ domain: "switch", service: "turn_on", data: { entity_id: "switch.mova_p10_ai_obstacle_picture" } }]), hass.services.slice(before));
  RC.closeRobovacCard();
  await open(DREAME(), home());
  const plain = all(sheet(), "div").find(d => d.getAttribute("data-robovac") === "in-3d");
  check("in-3d", !!plain && !all(plain, "button").some(b => b.getAttribute("data-robovac") === "floor-photos"), plain && plain.textContent);
  RC.closeRobovacCard();
  await open(DREAME({ link: { map: false, on: false, vacuum_entity: "vacuum.mova_p10" } }), home());
  check("in-3d", !all(sheet(), "div").some(d => d.getAttribute("data-robovac") === "in-3d"), "unlinked");
  RC.closeRobovacCard();
  // What its map has really sent, counted; with no photo, the phone is named instead. A map that names none: no line.
  for (const [photos, want] of [[0, true], [3, false]]) {
    await open(DREAME({ furnish: { allowed: true, pieces: 0, plain: 0, arrived: { rooms: 9, rugs: 9, furniture: 6, obstacles: 0, photos } } }), home());
    const b3 = all(sheet(), "div").find(d => d.getAttribute("data-robovac") === "in-3d").textContent;
    check("in-3d", b3.includes(`Its map has sent PadSpan: rooms 9, rugs 9, furniture 6, obstacles 0, photos ${photos}.`)
      && b3.includes("No photo has come from it yet") === want, b3);
    RC.closeRobovacCard();
  }
  await open(DREAME({ furnish: { allowed: true, pieces: 0, plain: 0 } }), home());
  check("in-3d", !sheet().textContent.includes("Its map has sent PadSpan"), "nothing known");
  RC.closeRobovacCard();
  // Build furniture from its map: only where Furnish can show its map (the status's furnish block), with how many plain
  // pieces wait; a press closes the card and opens Mapping → Furnish asking to build (panel.js ?robot=build).
  const pushed = [], realHistory = globalThis.history;
  globalThis.history = { pushState: (a, b, u) => pushed.push(u), replaceState() {}, state: null };
  await open(DREAME({ furnish: { allowed: true, pieces: 7, plain: 5 } }), home());
  const bb = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "build-furniture");
  const said = bb && bb.textContent;
  await press(bb);
  check("in-3d", said === "Build furniture from its map (5)" && pushed.at(-1) === "/padspan-ha?view=maps&tab=furnish&robot=build" && !sheet(), { said, pushed });
  // Rugs and Furniture (the owner, 2026-12-14: "Add a switch to import rugs in the robovac card and furniture page"):
  // two switches under Build, the house's settings; rugs alone: Build lays out just its rugs, with their count; a
  // press saves the setting (settings_set, never the robot's own services); both off: Build can't be pressed.
  {
    const h1 = await open(DREAME({ furnish: { allowed: true, pieces: 7, plain: 5, plain_rugs: 2, rugs: true, furniture: false } }), home());
    const b1 = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "build-furniture");
    const fsw = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "robot_build_furniture");
    const rsw = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "robot_build_rugs");
    check("in-3d", b1 && b1.textContent === "Lay out its rugs (2)" && rsw && rsw.getAttribute("aria-checked") === "true"
      && fsw && fsw.getAttribute("aria-checked") === "false", { said: b1 && b1.textContent });
    const svc0 = h1.services.length;
    await press(fsw);
    check("in-3d", h1.sent.some(m => m.type === "padspan_ha/settings_set" && m.robot_build_furniture === true && !("robot" in m))
      && h1.services.length === svc0, h1.sent.map(m => m.type));
    RC.closeRobovacCard();
    await open(DREAME({ furnish: { allowed: true, pieces: 7, plain: 5, plain_rugs: 2, rugs: false, furniture: true } }), home());
    const b2 = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "build-furniture");
    check("in-3d", b2 && b2.textContent === "Build furniture from its map (3)", b2 && b2.textContent);
    RC.closeRobovacCard();
    await open(DREAME({ furnish: { allowed: true, pieces: 7, plain: 5, plain_rugs: 2, rugs: false, furniture: false } }), home());
    const b3 = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "build-furniture");
    check("in-3d", b3 && b3.disabled === true, "both off: Build can't be pressed");
    RC.closeRobovacCard();
  }
  await open(DREAME({ furnish: { allowed: false, pieces: 0, plain: 0 } }), home());
  check("in-3d", !all(sheet(), "button").some(b => b.getAttribute("data-robovac") === "build-furniture"), "not allowed: no button");
  RC.closeRobovacCard();
  // Floors from the robot: only where Furnish offers it for this robot (the furnish block's floors); a press closes the
  // card and opens Mapping → Furnish pressing it there (panel.js ?robot=floors).
  await open(DREAME({ furnish: { allowed: true, pieces: 0, plain: 0, floors: true } }), home());
  const fl = all(sheet(), "button").find(b => b.getAttribute("data-robovac") === "build-floors");
  const flSaid = fl && fl.textContent;
  await press(fl);
  check("in-3d", flSaid === "Floors from the robovac" && pushed.at(-1) === "/padspan-ha?view=maps&tab=furnish&robot=floors" && !sheet(), { flSaid, pushed });
  await open(DREAME({ furnish: { allowed: true, pieces: 0, plain: 0, floors: false } }), home());
  check("in-3d", !all(sheet(), "button").some(b => b.getAttribute("data-robovac") === "build-floors"), "no floors: no button");
  RC.closeRobovacCard();
  globalThis.history = realHistory;
  localStorage.clear();
}

console.log(JSON.stringify({ cases, failures }));
