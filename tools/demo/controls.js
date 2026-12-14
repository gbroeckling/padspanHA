// The estate's whole-house control, for the public demo (fake_hass.js): what
// PadSpan Pro runs in a house beyond its lights, each in the room a visitor
// sees first on the flat Atlas (page=atlas, and the wall: page=atlas&kiosk=1).
// Every name here is made up; the estate itself (the panel's estate.js, also
// Sample mode's house) is left as it is.
//
//   presets   two Whole house presets (Vacation Mode & presets): "Good night"
//             (every light off but two dim ones: the entrance stairs' and the
//             ensuite's) and
//             "Evening" (the main floor warm and partly lit). Both light only
//             the main floor, so the scene row under the map shows them too.
//   audio     a Sonos in the Living Room, playing, matched to the room (Audio),
//             with its volume, mute, transport and off; Room off turns it off
//             with the room's lights
//   shades    the Living Room's shades (a cover), and its thermostat (climate)
//   garage    the left garage door's opener (a cover, device class garage) and
//             its lock, linked to its wall on the map (the door's card, Alarm
//             & security); its contact sensor follows the door
//   alarm     an Alarmo-like alarm panel with a code: the emergency button's
//             Arm home / away / night and Disarm, each asking first
//
// estateControls() answers what fake_hass.js folds into the house: the new
// states, each entity's room and integration (the entity registry), the
// garage lock's place on the map, the garage wall's links, the settings that
// turn these parts on, and call(), which answers their service calls in
// memory (a cover moves for a few seconds, the alarm takes a moment to arm
// away). Nothing leaves the page.

const VOLUME_STEP = 0.05;
// A cover's full travel in seconds, and how often it moves while it does.
const TRAVEL_S = { "cover.garage_door_left": 4, "cover.living_room_shades": 3 };
const TICK_MS = 250;
const ARMING_S = 4;   // Arm away's exit delay (Alarmo's "arming"), short for a demo
// Made-up music: no real song or artist.
const TRACKS = [
  { media_title: "Lanterns on the Water", media_artist: "The Cedar Room", media_album_name: "Low Tide" },
  { media_title: "Harbour at Eight", media_artist: "The Cedar Room", media_album_name: "Low Tide" },
  { media_title: "Slow Ferry", media_artist: "Northbound Quartet", media_album_name: "Crossings" },
];
// Home Assistant's feature bits: MediaPlayerEntityFeature (pause, volume set, mute, previous, next, on, off, volume
// step, stop, play), ClimateEntityFeature (target temperature, off, on), CoverEntityFeature (open, close, position,
// stop), AlarmControlPanelEntityFeature (home, away, night).
const PLAYER_FEATURES = 1 | 4 | 8 | 16 | 32 | 128 | 256 | 1024 | 4096 | 16384;
const CLIMATE_FEATURES = 1 | 128 | 256;
const COVER_FEATURES = 1 | 2 | 4 | 8;
const ALARM_FEATURES = 1 | 2 | 4;

/** The whole-house presets, in the shape the panel saves them (lights_map.js captureWholeHouse): every light, on or off. */
function presets(lights){
  const warm = (b) => ({ state: "on", brightness: b, color_mode: "color_temp", color_temp_kelvin: 2700 });
  const amber = (b) => ({ state: "on", brightness: b, color_mode: "rgb", rgb_color: [255, 170, 90] });
  const preset = (name, on) => ({ name, created_at: 1765900800,
    entities: Object.fromEntries(lights.map(eid => [eid, on[eid] || { state: "off" }])) });
  return [
    // A light at the foot of the entrance stairs and the ensuite's, both dim. The ensuite's is off by day and by night
    // (?night=1), so the scene row's tile never starts as "On" (a tap on an "On" tile turns its lights off instead).
    preset("Good night", { "light.foyer_cove_1": warm(26), "light.ensuite_cove_2": warm(18) }),
    preset("Evening", {
      "light.living_room_pot_3": warm(170), "light.living_room_pot_5": warm(170), "light.living_room_pot_6": warm(150),
      "light.living_room_pot_8": warm(150), "light.living_room_pot_10": warm(120),
      "light.living_room_cove_1": amber(140), "light.living_room_cove_3": amber(140), "light.living_room_cove_5": amber(160),
      "light.kitchen_cove_1": warm(130), "light.kitchen_pot_2": warm(90), "light.foyer_cove_2": warm(110),
      "light.sunroom_cove_1": amber(90), "light.primary_bedroom_cove_1": warm(70),
    }),
  ];
}

export function estateControls(STATES){
  const ago = (min) => new Date(Date.now() - min * 60e3).toISOString();
  const S = (state, attributes, min = 30) => ({ state, attributes, last_changed: ago(min), last_updated: ago(min), last_reported: ago(1) });
  const states = {
    "media_player.living_room": S("playing", { friendly_name: "Living Room", device_class: "speaker", supported_features: PLAYER_FEATURES,
      volume_level: 0.3, volume_step: VOLUME_STEP, is_volume_muted: false, media_content_type: "music", ...TRACKS[0] }, 12),
    "cover.living_room_shades": S("open", { friendly_name: "Living Room shades", device_class: "shade",
      supported_features: COVER_FEATURES, current_position: 100 }, 240),
    "climate.living_room": S("heat", { friendly_name: "Living Room thermostat", supported_features: CLIMATE_FEATURES,
      hvac_modes: ["off", "heat", "cool", "heat_cool", "auto"], hvac_action: "heating", current_temperature: 20.5, temperature: 21,
      min_temp: 7, max_temp: 30, target_temp_step: 0.5 }, 180),
    "cover.garage_door_left": S("closed", { friendly_name: "Garage door left", device_class: "garage",
      supported_features: 1 | 2 | 8, current_position: 0 }, 240),
    "lock.garage_door": S("locked", { friendly_name: "Garage door lock" }, 240),
    "alarm_control_panel.house": S("disarmed", { friendly_name: "House alarm", supported_features: ALARM_FEATURES,
      code_format: "number", code_arm_required: true, changed_by: null, open_sensors: null }, 300),
  };
  // Each one's room (an area id: the room's name as a slug) and its integration.
  const registry = {
    "media_player.living_room": { area_id: "living_room", platform: "sonos" },
    "cover.living_room_shades": { area_id: "living_room", platform: "somfy_mylink" },
    "climate.living_room": { area_id: "living_room", platform: "ecobee" },
    "cover.garage_door_left": { area_id: "garage", platform: "ratgdo" },
    "lock.garage_door": { area_id: "garage", platform: "zwave_js" },
    "alarm_control_panel.house": { area_id: null, platform: "alarmo" },
  };
  // The garage lock on the map, inside the garage past the left door's end (clear of the door's own tap line).
  const positions = { "lock.garage_door": { x_m: 29.2, y_m: 4.2, floor_id: "main" } };
  const lights = Object.keys(STATES).filter(e => e.startsWith("light.")).sort();
  const settings = {
    whole_house_presets: presets(lights),
    // Audio: the Sonos is the Living Room's (the matching card kept once), the common speakers offered.
    room_audio_matches: { living_room: ["media_player.living_room"] }, room_audio_matched: true, room_audio_speakers: true,
    // The classic layout's switches for the same parts (the display layout's are the screen's ⋯ ticks: shown).
    atlas_audio_enabled: true, atlas_shades_enabled: true, atlas_thermostats_enabled: true,
  };
  // The ⋯ list's lines for a room's sheet ("Show on this screen", per screen: off unless ticked).
  const shown = { room_controls: true, room_shades: true, room_climate: true };
  /** The left garage door's wall: its contact sensor stays the reading, the opener and the lock join it. */
  const linkBarriers = (barriers) => (barriers || []).map(b => (b.id === "garage_door_left"
    ? { ...b, linked_opener_entity_id: "cover.garage_door_left", linked_lock_entity_id: "lock.garage_door" } : b));

  // ── the services ──
  const moving = new Map();   // cover eid -> its interval
  let track = 0, arming = null;
  /** One cover's call: it moves toward 0 or 100 (or a position) a step a tick, "opening" or "closing" on the way. */
  function cover(h, eid, service, data){
    const s = h.get(eid);
    const pos = Number(s.attributes.current_position) || 0;
    const target = service === "open_cover" ? 100 : service === "close_cover" ? 0
      : service === "set_cover_position" ? Math.max(0, Math.min(100, Number(data.position))) : null;
    clearInterval(moving.get(eid)); moving.delete(eid);
    const settle = (p) => h.set(eid, p > 0 ? "open" : "closed", { current_position: p });
    if (service === "stop_cover" || target === null || !Number.isFinite(target) || target === pos) { settle(pos); follow(h, eid); return; }
    const step = 100 * (TICK_MS / 1000) / (TRAVEL_S[eid] || 4) * Math.sign(target - pos);
    h.set(eid, step > 0 ? "opening" : "closing");
    follow(h, eid);
    moving.set(eid, setInterval(() => {
      const now = Number(h.get(eid).attributes.current_position) || 0;
      const next = Math.round(step > 0 ? Math.min(target, now + step) : Math.max(target, now + step));
      if (next === target) { clearInterval(moving.get(eid)); moving.delete(eid); settle(next); }
      else h.set(eid, step > 0 ? "opening" : "closing", { current_position: next });
      follow(h, eid);
      h.push();
    }, TICK_MS));
  }
  /** The garage door's contact sensor (the wall's reading on the map) reads open while the door is not shut. */
  function follow(h, eid){
    if (eid !== "cover.garage_door_left") return;
    const s = h.get(eid), open = s.state !== "closed";
    if (h.get("binary_sensor.garage_door_left")) h.set("binary_sensor.garage_door_left", open ? "on" : "off");
  }
  function player(h, eid, service, data){
    const a = h.get(eid).attributes, cur = h.get(eid).state;
    const level = (v) => Math.round(Math.max(0, Math.min(1, v)) * 100) / 100;
    switch (service) {
      case "volume_up": h.set(eid, cur, { volume_level: level(a.volume_level + VOLUME_STEP) }); break;
      case "volume_down": h.set(eid, cur, { volume_level: level(a.volume_level - VOLUME_STEP) }); break;
      case "volume_set": h.set(eid, cur, { volume_level: level(Number(data.volume_level)) }); break;
      case "volume_mute": h.set(eid, cur, { is_volume_muted: data.is_volume_muted === true }); break;
      case "turn_off": h.set(eid, "off"); break;
      case "turn_on": case "media_play": h.set(eid, "playing"); break;
      case "media_pause": h.set(eid, "paused"); break;
      case "media_stop": h.set(eid, "idle"); break;
      case "media_play_pause": h.set(eid, cur === "playing" ? "paused" : "playing"); break;
      case "media_next_track": case "media_previous_track":
        track = (track + (service === "media_next_track" ? 1 : TRACKS.length - 1)) % TRACKS.length;
        h.set(eid, cur === "off" || cur === "idle" ? "playing" : cur, TRACKS[track]); break;
      default: return false;
    }
    return true;
  }
  function climate(h, eid, service, data){
    const s = h.get(eid), a = s.attributes;
    const action = (mode, target) => (mode === "off" ? "off" : mode === "cool" ? (target < a.current_temperature ? "cooling" : "idle")
      : target > a.current_temperature ? "heating" : "idle");
    if (service === "set_temperature" && Number.isFinite(Number(data.temperature))) {
      const v = Math.max(a.min_temp, Math.min(a.max_temp, Number(data.temperature)));
      h.set(eid, data.hvac_mode || s.state, { temperature: v, hvac_action: action(data.hvac_mode || s.state, v) });
    } else if (service === "set_hvac_mode" && a.hvac_modes.includes(data.hvac_mode)) {
      h.set(eid, data.hvac_mode, { hvac_action: action(data.hvac_mode, a.temperature) });
    } else if (service === "turn_off") h.set(eid, "off", { hvac_action: "off" });
    else if (service === "turn_on") h.set(eid, "heat", { hvac_action: action("heat", a.temperature) });
    else return false;
    return true;
  }
  /** An Alarmo-like panel: a code for every arm and disarm; away arms after its exit delay. */
  function alarm(h, eid, service, data){
    const MODE = { alarm_arm_home: "armed_home", alarm_arm_away: "armed_away", alarm_arm_night: "armed_night", alarm_disarm: "disarmed" };
    const to = MODE[service];
    if (!to) return false;
    if (!String(data.code || "").trim()) throw new Error("A code is needed");
    clearTimeout(arming); arming = null;
    if (to === "armed_away") {
      h.set(eid, "arming", { changed_by: "Demo", next_state: to });
      arming = setTimeout(() => { arming = null; if (h.get(eid).state === "arming") { h.set(eid, to, { next_state: null }); h.push(); } }, ARMING_S * 1000);
    } else h.set(eid, to, { changed_by: "Demo", next_state: null });
    return true;
  }
  /** One entity's service call, if it is one of these: true when answered (fake_hass.js then leaves it alone). h: {get,
   *  set, push} over the house's states. Throws as Home Assistant would refuse it (the alarm without its code). */
  function call(h, domain, service, eid, data){
    if (!Object.prototype.hasOwnProperty.call(states, eid) || !h.get(eid)) return false;
    if (domain === "cover") { cover(h, eid, service, data); return true; }
    if (domain === "media_player") return player(h, eid, service, data);
    if (domain === "climate") return climate(h, eid, service, data);
    if (domain === "alarm_control_panel") return alarm(h, eid, service, data);
    return false;
  }
  return { states, registry, positions, settings, shown, linkBarriers, call };
}
