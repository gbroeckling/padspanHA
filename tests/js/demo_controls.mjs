// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The public demo's whole-house control (tools/demo/controls.js), run for
// real on the estate: the presets, the Living Room's speaker, shades and
// thermostat, the garage door's opener and lock, and the alarm panel. Each
// part is read by the panel's own rules (scene_row.js for the scene row's
// presets, room_controls.js for the room sheet, alarm_panel.js for the
// emergency button), and each service call changes the house in memory, its
// timers driven by hand (a cover's travel, the alarm's exit delay).
//
// usage: demo_controls.mjs <repo root>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";

const ROOT = process.argv[2];
if (!ROOT) { console.error("usage: demo_controls.mjs <repo root>"); process.exit(2); }
const WWW = join(ROOT, "custom_components", "padspan_ha", "www", "padspan-ha");
const url = (...p) => pathToFileURL(join(...p)).href;

// Timers by hand: the controls' covers and alarm run on these.
let clock = 0;
const timers = new Map();
let nextId = 1;
const add = (fn, ms, every) => { const id = nextId++; timers.set(id, { fn, at: clock + ms, every }); return id; };
globalThis.setTimeout = (fn, ms = 0) => add(fn, ms, 0);
globalThis.setInterval = (fn, ms = 0) => add(fn, ms, ms);
globalThis.clearTimeout = globalThis.clearInterval = (id) => { timers.delete(id); };
const advance = (ms) => {
  const end = clock + ms;
  for (;;) {
    let due = null;
    for (const [id, t] of timers) if (t.at <= end && (!due || t.at < due[1].at)) due = [id, t];
    if (!due) break;
    const [id, t] = due;
    clock = t.at;
    if (t.every) t.at += t.every; else timers.delete(id);
    t.fn();
  }
  clock = end;
};

const { estateFixture } = await import(url(WWW, "estate.js"));
const { estateControls } = await import(url(ROOT, "tools", "demo", "controls.js"));
const SR = await import(url(WWW, "views", "scene_row.js"));
const RC = await import(url(WWW, "views", "room_controls.js"));
const AL = await import(url(WWW, "views", "alarm_panel.js"));

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");

const { MODEL, STATES } = estateFixture(new URLSearchParams(""));
const C = estateControls(STATES);
// The house as fake_hass.js folds it together.
let states = { ...JSON.parse(JSON.stringify(STATES)), ...JSON.parse(JSON.stringify(C.states)) };
const positions = { ...MODEL.light_positions_m, ...C.positions };
let pushes = 0;
const h = {
  get: (eid) => states[eid],
  set: (eid, state, attrs) => { const o = states[eid]; states = { ...states, [eid]: { ...o, state, attributes: { ...o.attributes, ...(attrs || {}) } } }; },
  push: () => { pushes++; },
};
const call = (domain, service, eid, data = {}) => C.call(h, domain, service, eid, data);
const S = (eid) => states[eid];
const A = (eid) => states[eid].attributes;

// ── what the house gains ────────────────────────────────────────────────────
const rooms = new Set(Object.keys(MODEL.room_geometry_m).map(slug));
check("every new entity is in a room the estate has (or none, the alarm)",
  Object.entries(C.registry).every(([eid, r]) => states[eid] && (r.area_id === null ? eid.startsWith("alarm_control_panel.") : rooms.has(r.area_id))), C.registry);
check("the speaker, shades and thermostat are the Living Room's; the garage door and its lock the Garage's",
  ["media_player.living_room", "cover.living_room_shades", "climate.living_room"].every(e => C.registry[e].area_id === "living_room")
  && ["cover.garage_door_left", "lock.garage_door"].every(e => C.registry[e].area_id === "garage"));
check("the garage lock is placed inside the garage", (() => {
  const p = C.positions["lock.garage_door"], P = MODEL.room_geometry_m.Garage.points_m;
  let inside = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
    const [xi, yi] = P[i], [xj, yj] = P[j];
    if ((yi > p.y_m) !== (yj > p.y_m) && p.x_m < (xj - xi) * (p.y_m - yi) / (yj - yi) + xi) inside = !inside;
  }
  return inside && p.floor_id === "main";
})());
const bars = C.linkBarriers(MODEL.rf_barriers_m);
const left = bars.find(b => b.id === "garage_door_left");
check("the left garage door's wall gains the opener and the lock, its sensor kept",
  left.linked_entity_id === "binary_sensor.garage_door_left" && left.linked_opener_entity_id === "cover.garage_door_left"
  && left.linked_lock_entity_id === "lock.garage_door", left);
check("no other wall changes", bars.filter(b => b.id !== "garage_door_left").every((b, i) => JSON.stringify(b) === JSON.stringify(MODEL.rf_barriers_m.filter(x => x.id !== "garage_door_left")[i])));
check("the estate itself is untouched (the garage wall in the estate has no opener)",
  !MODEL.rf_barriers_m.find(b => b.id === "garage_door_left").linked_opener_entity_id);

// ── the presets ─────────────────────────────────────────────────────────────
const presets = C.settings.whole_house_presets;
const lights = Object.keys(STATES).filter(e => e.startsWith("light."));
const named = Object.fromEntries(presets.map(p => [p.name, p]));
check("two presets, Good night and Evening", presets.length === 2 && named["Good night"] && named.Evening, presets.map(p => p.name));
check("each preset sets every light of the house, on or off", presets.every(p => lights.every(e => ["on", "off"].includes((p.entities[e] || {}).state))
  && Object.keys(p.entities).length === lights.length));
const onOf = (p) => Object.entries(p.entities).filter(([, s]) => s.state === "on").map(([e]) => e);
check("Good night: two lights on, both dim (under 15 %)", onOf(named["Good night"]).length === 2
  && onOf(named["Good night"]).every(e => named["Good night"].entities[e].brightness < 0.15 * 255), onOf(named["Good night"]));
check("Evening: part of the house on, warm", onOf(named.Evening).length >= 8 && onOf(named.Evening).length < lights.length / 2
  && onOf(named.Evening).every(e => { const s = named.Evening.entities[e]; return s.color_temp_kelvin <= 3000 || (s.rgb_color && s.rgb_color[0] === 255); }));
const floorOf = (e) => (positions[e] || {}).floor_id || null;
const tiles = SR.presetScenesOf(presets, { placed: positions, floorOf });
check("both presets are scene-row tiles (all their lights on the main floor)", tiles.length === 2 && tiles.every(t => t.floor === "main"), tiles.map(t => [t.name, t.floor]));
// A tile whose lights are all on is a tap that turns them off: by day and by night neither starts so.
for (const night of ["0", "1"]) {
  const st = estateFixture(new URLSearchParams("night=" + night)).STATES;
  const isOn = (e) => (st[e] ? st[e].state === "on" : null);
  check(`night=${night}: neither preset's tile starts as On`, tiles.every(t => SR.sceneStateOf(t.all, isOn) !== "on"), tiles.map(t => SR.sceneStateOf(t.all, isOn)));
}

// ── the room sheet's parts, by the panel's own rules ───────────────────────
const hass = { states, entities: Object.fromEntries(Object.entries(C.registry).map(([e, r]) => [e, { entity_id: e, ...r }])) };
const players = RC.audioPlayers(hass, false, true);
check("Audio offers the Sonos (a common speaker, without the tick)", players.length === 1 && players[0].eid === "media_player.living_room" && players[0].system === "Sonos", players);
check("Audio matches it to the Living Room", JSON.stringify(RC.cleanMatches(C.settings.room_audio_matches)) === JSON.stringify({ living_room: ["media_player.living_room"] })
  && C.settings.room_audio_matched === true && C.settings.room_audio_speakers === true);
check("its room is an area the map has", RC.mapRooms({ ...MODEL, areas: Object.keys(MODEL.room_geometry_m).map(n => ({ id: slug(n), name: n })) })
  .some(r => r.area_id === "living_room" && RC.areaOf(hass, "media_player.living_room") === "living_room"));
const P = A("media_player.living_room");
check("the speaker plays, with a level, mute, off and on, play and pause, steps and a title", S("media_player.living_room").state === "playing"
  && [RC.VOLUME_SET, RC.VOLUME_MUTE, RC.TURN_OFF, RC.TURN_ON, RC.VOLUME_STEP, RC.PLAY, RC.PAUSE].every(b => (P.supported_features & b) === b)
  && typeof P.volume_level === "number" && P.media_title && P.media_artist);
check("the shades are a shade, the garage door is not", RC.isShade(hass, "cover.living_room_shades") && !RC.isShade(hass, "cover.garage_door_left")
  && !RC.isShade(hass, "cover.garage_door_left", RC.openersOf({ rf_barriers_m: bars }, states, [])));
check("the garage door is an opener by its wall's link", RC.openersOf({ rf_barriers_m: bars }, states, []).has("cover.garage_door_left"));
check("the thermostat has a setpoint and a mode", (A("climate.living_room").supported_features & 1) === 1
  && typeof A("climate.living_room").temperature === "number" && A("climate.living_room").hvac_modes.includes(S("climate.living_room").state));
check("the ⋯ lines for the sheet's Audio, Shades and Thermostats are ticked",
  C.shown.room_controls === true && C.shown.room_shades === true && C.shown.room_climate === true);

// ── the speaker ─────────────────────────────────────────────────────────────
const MP = "media_player.living_room";
const v0 = A(MP).volume_level;
call("media_player", "volume_up", MP);
check("volume_up raises the level one step", Math.abs(A(MP).volume_level - (v0 + A(MP).volume_step)) < 1e-9, A(MP).volume_level);
call("media_player", "volume_down", MP); call("media_player", "volume_down", MP);
check("volume_down lowers it", Math.abs(A(MP).volume_level - (v0 - A(MP).volume_step)) < 1e-9, A(MP).volume_level);
call("media_player", "volume_set", MP, { volume_level: 0.62 });
check("volume_set sets it", A(MP).volume_level === 0.62);
call("media_player", "volume_set", MP, { volume_level: 7 });
check("volume_set never past 100 %", A(MP).volume_level === 1);
call("media_player", "volume_mute", MP, { is_volume_muted: true });
check("volume_mute mutes", A(MP).is_volume_muted === true);
call("media_player", "volume_mute", MP, { is_volume_muted: false });
check("and unmutes", A(MP).is_volume_muted === false);
call("media_player", "media_play_pause", MP);
check("media_play_pause pauses", S(MP).state === "paused");
call("media_player", "media_play_pause", MP);
check("and plays again", S(MP).state === "playing");
const t0 = A(MP).media_title;
call("media_player", "media_next_track", MP);
check("media_next_track changes the title", A(MP).media_title !== t0 && S(MP).state === "playing");
call("media_player", "media_previous_track", MP);
check("media_previous_track goes back", A(MP).media_title === t0);
call("media_player", "turn_off", MP);
check("turn_off turns it off (Room off's call)", S(MP).state === "off" && !RC.playerOn(S(MP), "sonos"));
call("media_player", "turn_on", MP);
check("turn_on plays again", S(MP).state === "playing");
check("a service it has no answer for is left to the fake", call("media_player", "select_source", MP, { source: "x" }) === false);

// ── the thermostat ──────────────────────────────────────────────────────────
const CL = "climate.living_room";
call("climate", "set_temperature", CL, { temperature: 22.5 });
check("set_temperature sets the setpoint", A(CL).temperature === 22.5 && A(CL).hvac_action === "heating");
call("climate", "set_temperature", CL, { temperature: 99 });
check("never past its max", A(CL).temperature === A(CL).max_temp);
call("climate", "set_hvac_mode", CL, { hvac_mode: "cool" });
check("set_hvac_mode sets the mode", S(CL).state === "cool");
call("climate", "set_hvac_mode", CL, { hvac_mode: "sauna" });
check("a mode it doesn't have changes nothing", S(CL).state === "cool");
call("climate", "turn_off", CL);
check("turn_off", S(CL).state === "off");
call("climate", "turn_on", CL);
check("turn_on", S(CL).state === "heat");

// ── the covers ──────────────────────────────────────────────────────────────
const SH = "cover.living_room_shades";
call("cover", "close_cover", SH);
check("close_cover: closing at once", S(SH).state === "closing");
advance(1000);
check("part way a second later", S(SH).state === "closing" && A(SH).current_position > 0 && A(SH).current_position < 100, A(SH).current_position);
call("cover", "stop_cover", SH);
const stopped = A(SH).current_position;
advance(5000);
check("stop_cover stops it where it is, open", S(SH).state === "open" && A(SH).current_position === stopped && stopped > 0);
call("cover", "set_cover_position", SH, { position: 20 });
advance(5000);
check("set_cover_position moves it there", S(SH).state === "open" && A(SH).current_position === 20);
call("cover", "close_cover", SH);
advance(5000);
check("closed after its travel", S(SH).state === "closed" && A(SH).current_position === 0);
check("a pushed hass while it moves", pushes > 5, pushes);
const GD = "cover.garage_door_left";
call("cover", "open_cover", GD);
check("the garage door opens; its contact sensor reads open at once", S(GD).state === "opening" && S("binary_sensor.garage_door_left").state === "on");
advance(10000);
check("open after its travel", S(GD).state === "open" && A(GD).current_position === 100 && S("binary_sensor.garage_door_left").state === "on");
call("cover", "close_cover", GD);
advance(10000);
check("and closed again, the sensor with it", S(GD).state === "closed" && S("binary_sensor.garage_door_left").state === "off");

// ── the alarm ───────────────────────────────────────────────────────────────
const AP = "alarm_control_panel.house";
const panel = () => AL.alarmPanels(states).find(p => p.eid === AP);
check("the emergency button finds the alarm, disarmed", !!panel() && panel().state === "disarmed");
check("it offers Arm home, away and night", AL.actionsFor(panel()).map(a => a.service).join() === "alarm_arm_home,alarm_arm_away,alarm_arm_night");
check("arming and disarming ask for a number code", AL.codeFor(panel().attrs, true) === "number" && AL.codeFor(panel().attrs, false) === "number");
let refused = null;
try { call("alarm_control_panel", "alarm_arm_away", AP, {}); } catch (e) { refused = e; }
check("no code: refused, as Home Assistant would", !!refused && S(AP).state === "disarmed");
call("alarm_control_panel", "alarm_arm_away", AP, { code: "1234" });
check("Arm away: arming first (its exit delay)", S(AP).state === "arming" && AL.actionsFor(panel())[0].service === "alarm_disarm");
advance(10000);
check("then armed away", S(AP).state === "armed_away");
call("alarm_control_panel", "alarm_disarm", AP, { code: "1234" });
check("Disarm", S(AP).state === "disarmed");
call("alarm_control_panel", "alarm_arm_night", AP, { code: "1234" });
check("Arm night at once", S(AP).state === "armed_night");
call("alarm_control_panel", "alarm_arm_away", AP, { code: "1234" });
call("alarm_control_panel", "alarm_disarm", AP, { code: "1234" });
advance(10000);
check("a disarm during the exit delay stays disarmed", S(AP).state === "disarmed");

check("nothing else is answered by the controls (a light is the fake's)", call("light", "turn_on", "light.kitchen_pot_1") === false);

console.log(JSON.stringify({ cases, failures }));
