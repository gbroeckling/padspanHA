// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Atlas outdoor weather (docs/IDEA_ATLAS_WEATHER.md): subtle rain or snow
// drawn everywhere OUTSIDE the floor plates, never over a room or a slab,
// and never between two stacked floors (that is inside the house).
//
// It is an HTML overlay laid over the Atlas SVG, not part of it. The SVG is
// rebuilt from a string on every poll; the overlay is one persistent element
// per surface ("slot") that is moved into each new stage, so its tiles and
// mask are made once and its animations keep their phase (every animation
// delay is anchored to the clock, the way the emergency ring's pulse is).
// Nothing here reads anything the panel does not already hold — hass.states
// and the settings payload — and nothing is ever sent to Home Assistant but
// the opt-in usage report's closed-vocabulary counts, once per page load.
//
// The rules (the owner's, final):
//   setting off                                   -> nothing at all
//   rain sensor set, reading dry                  -> off
//   on/off rain sensor wet under a clear sky      -> off (dew or frost)
//   rain sensor stopped reporting (last seen > 3 h) -> no reading from it (2026-11-02: "it's showing its raining, and it's not")
//   on/off rain sensor wet > 3 h, weather not wet -> off: stuck (2026-11-21: "why is the wall computer showing the atlas with rain, it is not raining?")
//   no rain sensor (or no reading from it)        -> wet = weather condition
//   wet, alone                                    -> light rain
//   wet + rainfall warning, or condition pouring  -> heavy rain
//   wet + condition snowy/snowy-rainy, or <= 1 °C -> light snow
//   wet + snowfall warning                        -> heavy snow + rim
// The rain sensor alone only ever means LIGHT rain; a numeric one is wet
// above 0 and never scales the intensity. A rain sensor that is a wet
// surface (a binary one) is overruled by a weather entity saying the sky is
// clear: dew and frost wet it on clear mornings (2026-10-06: rain on
// the Atlas all morning, the sensor at 3029 mV, the sky partly cloudy). A
// gauge (a number) catches rain that falls and is never overruled, nor is an
// on/off sensor a helper makes from one (a template, a threshold). The cost:
// a shower the weather entity's hourly forecast missed shows no rain.
// A rain sensor that has stopped reporting is no reading, not rain: one that
// went silent while wet stays "on", and Zigbee2MQTT's retained state replays
// that after every restart, so it never goes unavailable and its last_changed
// looks recent. Only its device's last-seen sensor tells.
// An on/off rain sensor that has said wet for more than 3 hours while the
// weather entity does not say it is raining or snowing is stuck, not rain
// (2026-11-21: a solar rain sensor on for 30 hours, still reporting every
// minute; rain on the wall screen as soon as the sky turned cloudy). How
// long it has been wet comes from the backend (rain_wet.py): last_changed
// cannot tell, as Zigbee2MQTT's replay after a restart resets it. A shower
// the forecast missed still shows for its first 3 hours, and once the
// weather entity says it is wet the sensor is believed again. A gauge, and
// an on/off sensor a helper makes, keep their rules: what they caught fell.

// prefers-reduced-motion: the panel's one check (it imports nothing itself). Behind its own .catch, so nothing
// this module loads can take the Atlas's weather down: should it fail, the weather moves as it did.
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { prefersStill } = await import(`./iso_motion.js${_shared}`)
  .catch(() => import(`./iso_motion.js${new URL(import.meta.url).search}`))
  .catch(() => ({ prefersStill: () => false }));

// ── Vocabulary ───────────────────────────────────────────────────────────────
export const WET_CONDITIONS = ["rainy", "pouring", "snowy", "snowy-rainy", "hail", "lightning-rainy"];
const SNOW_CONDITIONS = new Set(["snowy", "snowy-rainy"]);
export const SNOW_AT_OR_BELOW_C = 1;
// Where a weather warning can come from. Core: Environment Canada, MeteoAlarm
// (EU), DWD and NINA (DE), Météo-France. USA: core NWS has no alerts, only
// the custom weatheralerts / nws_alerts. UK and Australia: nothing standard.
export const WARNING_PLATFORMS = ["env_canada", "meteoalarm", "dwd_weather_warnings", "nina",
  "meteo_france", "weatheralerts", "nws_alerts"];
// The registry names an entity's integration by its DOMAIN: Environment
// Canada's is environment_canada (env_canada is its library, and this
// feature's word for it).
const PLATFORM_ALIASES = { environment_canada: "env_canada" };
export const STRENGTH_MIN = 0.5, STRENGTH_MAX = 1.5;

// The opt-in usage report's words for this feature (telemetry.py
// WEATHER_EVENTS holds the same lists; tests/test_atlas_weather.py keeps them
// equal). Names only: never an entity id, never alert text.
export const WEATHER_ERROR_KINDS = ["mask_build", "mask_unsupported", "tiles", "decision", "mount", "source"];
export const WEATHER_SHOWN_STATES = ["light_rain", "heavy_rain", "light_snow", "heavy_snow", "still"];
export const WEATHER_SOURCES = ["rain_sensor", "condition", "none",
  ...WARNING_PLATFORMS.map(p => `warning:${p}`), "warning:other"];
// What the decision set aside on purpose: a wet rain sensor overruled by a
// clear sky; a chosen warning entity that is a leak detector, ignored; a rain
// sensor that has stopped reporting; one stuck on wet.
export const WEATHER_NOTE_KINDS = ["sensor_overruled", "warning_ignored", "sensor_stale", "sensor_stuck"];
export const WEATHER_EVENTS = [
  ...WEATHER_ERROR_KINDS.map(k => `weather_error:${k}`),
  ...WEATHER_SHOWN_STATES.map(k => `weather_shown:${k}`),
  ...WEATHER_SOURCES.map(k => `weather_source:${k}`),
  ...WEATHER_NOTE_KINDS.map(k => `weather_note:${k}`),
];
const _ALLOWED = new Set(WEATHER_EVENTS);
const _counted = new Set();
/** Count `name` once per page load, and only a name from the closed list. */
export function countWeatherOnce(name, send){
  if (!_ALLOWED.has(name) || _counted.has(name)) return false;
  _counted.add(name);
  try { if (typeof send === "function") send(name); } catch (_) { /* the report must never be the error */ }
  return true;
}
export function _resetWeatherCountsForTests(){ _counted.clear(); }

// ── Settings ─────────────────────────────────────────────────────────────────
// The five keys (settings_store.py), and when the rain sensor turned wet
// (atlas_weather_rain_wet_since, epoch seconds, kept by rain_wet.py; 0 or
// missing is not known, and then the stuck rule never applies). A setting
// that never arrived is not "off": the host only builds this once
// settings_get has answered.
export function weatherSettingsFrom(s){
  const src = s || {};
  const id = (v) => (typeof v === "string" ? v.trim() : "");
  const k = Number(src.atlas_weather_strength);
  const wet = typeof src.atlas_weather_rain_wet_since === "number" ? src.atlas_weather_rain_wet_since : NaN;
  return {
    enabled: src.atlas_weather_enabled !== false,
    rainEntity: id(src.atlas_weather_rain_entity),
    conditionEntity: id(src.atlas_weather_condition_entity),
    warningEntity: id(src.atlas_weather_warning_entity),
    strength: Math.max(STRENGTH_MIN, Math.min(STRENGTH_MAX, Number.isFinite(k) ? k : 1)),
    rainWetSinceMs: Number.isFinite(wet) && wet > 0 ? wet * 1000 : null,
  };
}

// ── Reading Home Assistant ───────────────────────────────────────────────────
// unknown / unavailable / missing is NO SIGNAL — never wet, never dry.
function reading(st){
  if (!st || typeof st !== "object") return null;
  const v = String(st.state ?? "").trim();
  if (!v || v === "unknown" || v === "unavailable") return null;
  return v;
}

/** true wet, false dry, null no signal. binary on/off, or numeric > 0. */
export function rainReading(st){
  const v = reading(st);
  if (v === null) return null;
  const lv = v.toLowerCase();
  if (lv === "on") return true;
  if (lv === "off") return false;
  const n = Number(v);
  return Number.isFinite(n) ? n > 0 : null;
}

// A rain sensor whose device has not been heard from for this long is no reading.
export const RAIN_STALE_MS = 3 * 60 * 60 * 1000;
const LAST_SEEN = /last[ _-]?seen$/i;
/** When the rain sensor's device last reported (ms), if that is too long ago
 *  (RAIN_STALE_MS before nowMs), else null. The device's last-seen sensor: the
 *  registry's same device_id, device class timestamp (hass.entities carries no
 *  device class: the state does), its id or name ending "last seen". None, or
 *  none with a time in it, is null: nothing says the sensor stopped. */
export function rainSensorStaleSince(eid, states, entities, nowMs){
  const reg = entities && typeof entities === "object" ? entities : null;
  const device = reg && reg[eid] && reg[eid].device_id;
  if (!device || !Number.isFinite(nowMs)) return null;
  let seen = null;
  for (const [sib, r] of Object.entries(reg)) {
    if (!r || r.device_id !== device) continue;
    const st = states && states[sib];
    const a = (st && st.attributes) || {};
    if (a.device_class !== "timestamp" || reading(st) === null) continue;
    if (![sib, r.name, a.friendly_name].some(n => LAST_SEEN.test(String(n || "")))) continue;
    const t = Date.parse(st.state);
    if (Number.isFinite(t) && (seen === null || t > seen)) seen = t;
  }
  return seen !== null && nowMs - seen > RAIN_STALE_MS ? seen : null;
}

/** The rain-sensor setting's list: only entities that say whether it is
 *  raining NOW (any reading above 0 is wet), never a rain device's other
 *  readings and never a water-leak detector.
 *   - a binary sensor whose OWN name is about rain ("Rain", "Raining",
 *     "Regen"): the entity registry's name for it, not its device's — on a
 *     device called "Rain-" every entity's friendly name says "Rain" (its
 *     cleaning reminder, its light level). An entity with no name of its
 *     own is the device's main one and goes by the device's name. A leak
 *     detector is device class moisture, named "Moisture" or after a room.
 *   - a rain rate: device class precipitation_intensity.
 *   - a gauge's latest reading: device class precipitation (Home
 *     Assistant's ACCUMULATED rain) only as state class measurement —
 *     Netatmo's gauge; Buienradar's "rain last 24h" says nothing, a total.
 *  Never a diagnostic or config entity, a running total (state class
 *  total*) or a chance (%). A raw rain voltage (a solar sensor's "Rain
 *  intensity" in mV) reads above 0 when dry, so a name alone never lists a
 *  numeric sensor. */
const RAIN_NAME = /\b(rain|regen|pluie|lluvi|piogg)/i;
export function rainSensorIds(states, entities){
  const st = states || {}, reg = entities || {};
  const a = (eid, k) => String((st[eid] && st[eid].attributes && st[eid].attributes[k]) || "").trim();
  const ownName = (eid) => { const r = reg[eid]; return String((r && r.name) || a(eid, "friendly_name") || eid); };
  return Object.keys(st).filter(eid => {
    const r = reg[eid];
    if (r && r.entity_category) return false;
    const dc = a(eid, "device_class"), sc = a(eid, "state_class");
    if (/^total/.test(sc) || a(eid, "unit_of_measurement") === "%") return false;
    if (eid.startsWith("binary_sensor.")) return RAIN_NAME.test(ownName(eid));
    if (!eid.startsWith("sensor.")) return false;
    return dc === "precipitation_intensity" || (dc === "precipitation" && sc === "measurement");
  }).sort();
}

/** The weather entity used when none is chosen: the first weather.* (by id)
 *  with a reading, else the first at all. Onboarding makes Met.no's
 *  weather.forecast_home, so nearly every install has one. */
export function firstWeatherEntity(states){
  const ids = Object.keys(states || {}).filter(e => e.startsWith("weather.")).sort();
  return ids.find(e => reading(states[e]) !== null) || ids[0] || "";
}

/** The weather entity's temperature in °C, or null. */
export function temperatureC(st){
  const a = (st && st.attributes) || {};
  const t = Number(a.temperature);
  if (a.temperature === null || a.temperature === undefined || a.temperature === "" || !Number.isFinite(t)) return null;
  return /F/i.test(String(a.temperature_unit || "")) ? (t - 32) * 5 / 9 : t;
}

// Which integration an entity comes from: the entity registry's platform
// (hass.entities), else what its id says.
export function platformOf(eid, states, entities){
  const reg = entities && entities[eid];
  if (reg && reg.platform) { const p = String(reg.platform); return PLATFORM_ALIASES[p] || p; }
  const e = String(eid || "");
  if (/^binary_sensor\.meteoalarm/.test(e)) return "meteoalarm";
  if (/^sensor\..*_(current|advance)_warning_level$/.test(e)) return "dwd_weather_warnings";
  if (/^binary_sensor\.warning_.+_\d+$/.test(e)) return "nina";
  if (/^sensor\..*_weather_alert$/.test(e)) return "meteo_france";
  if (/^sensor\.weatheralerts/.test(e)) return "weatheralerts";
  if (/^sensor\.nws_alerts/.test(e)) return "nws_alerts";
  const attrib = String((states && states[e] && states[e].attributes && states[e].attributes.attribution) || "");
  if (/_warnings$/.test(e) && /environment canada|eccc/i.test(attrib)) return "env_canada";
  return "";
}

// Environment Canada makes warnings/watches/advisories/statements/endings
// sensors (only the first is warnings); DWD a current and an advance level.
// Météo-France makes forecast sensors beside its one alert sensor — "Next
// rain" carries "Pluie faible" whenever rain is due, which is no warning —
// so only "<dept> Weather alert" counts: its id, or its state, which is
// always a vigilance colour (Vert / Jaune / Orange / Rouge).
function isWarningSensor(eid, platform, entities, states){
  const tk = String((entities && entities[eid] && entities[eid].translation_key) || "");
  if (platform === "env_canada") return tk === "warnings" || /_warnings$/.test(eid);
  if (platform === "dwd_weather_warnings") return tk === "current_warning_level" || /current_warning_level/.test(eid);
  if (platform === "meteo_france") {
    const v = reading(states && states[eid]);
    return /_weather_alert$/.test(eid) || (v !== null && /^(vert|jaune|orange|rouge)$/i.test(v));
  }
  return eid.startsWith("sensor.") || eid.startsWith("binary_sensor.");
}

/** The house's own alarms, the device classes Emergency covers (light_codes.js
 *  EMERGENCY_CLASSES, held equal by tests/test_atlas_weather.py): a water-leak,
 *  smoke, gas or CO detector. A house often names one "… Flood Warning" or
 *  "… Smoke Alert", and none says anything about rain or snow. */
const HOUSE_ALARM_CLASSES = ["moisture", "smoke", "gas", "carbon_monoxide"];
export function isHouseAlarm(eid, states){
  const st = states && eid ? states[eid] : null;
  return !!(st && st.attributes && HOUSE_ALARM_CLASSES.includes(st.attributes.device_class));
}

/** The chosen warning entity, unless it is one of the house's alarms: a leak
 *  detector picked before the list left them out (0.38.94) is still stored
 *  (a real home's "Emergency Flood Warning", 2026-10-06), and so could a smoke or
 *  CO alarm picked before 0.38.146 (engram #1459); either is ignored. */
export function chosenWarning(cfg, states){
  const eid = cfg && cfg.warningEntity;
  return eid && !isHouseAlarm(eid, states) ? eid : "";
}

/** The warning entities to read: the chosen one, else every detected one. */
export function warningEntities(cfg, states, entities){
  const chosen = chosenWarning(cfg, states);
  if (chosen) return [chosen];
  const out = [];
  for (const eid of Object.keys(states || {})) {
    if (!eid.startsWith("sensor.") && !eid.startsWith("binary_sensor.")) continue;
    const p = platformOf(eid, states, entities);
    if (WARNING_PLATFORMS.includes(p) && isWarningSensor(eid, p, entities, states)) out.push(eid);
  }
  return out.sort();
}

/** The warnings setting's list: the detected warning sensors first, then
 *  anything else that calls itself a warning or an alert (a template sensor
 *  of your own, say) — but never one of the house's alarms (isHouseAlarm). */
export function warningPickerIds(states, entities){
  const st = states || {};
  const found = warningEntities({}, st, entities);
  const name = (eid) => String((st[eid] && st[eid].attributes && st[eid].attributes.friendly_name) || eid);
  return [...found, ...Object.keys(st).sort().filter(eid => /^(binary_sensor|sensor)\./.test(eid) && !found.includes(eid)
    && !isHouseAlarm(eid, st) && /warn|alert|avertissement|vigilance/i.test(`${name(eid)} ${eid}`))];
}

// An alert sensor is quiet at 0 / off / Vert (Météo-France's green).
function alertActive(st){
  const v = reading(st);
  if (v === null) return false;
  const lv = v.toLowerCase();
  if (["off", "0", "none", "no", "false", "vert", "green", "inactive", "clear"].includes(lv)) return false;
  const n = Number(v);
  return Number.isFinite(n) ? n > 0 : true;
}

// The words, case-insensitive. English is the rule (rain / rainfall / snow /
// snowfall); the German, French, Dutch, Spanish and Italian words are there
// because DWD and NINA write only German, Météo-France only French, and
// MeteoAlarm often the local language — the fallbacks have to work outside
// Canada. "Rainier", "Regensburg" and "Rains County" are not rain: place
// names are skipped by key and the words end where a word ends.
const RAIN_WORDS = [/\brain(?:fall|s?storms?|y|s)?\b/i, /regen(?![a-zäöüß])/i, /\bpluie/i, /\blluvi/i, /\bpiogg/i];
const SNOW_WORDS = [/\bsnow(?:fall|s?storms?|y|s|squalls?)?\b/i, /schnee/i, /\bsneeuw/i, /\bneige/i, /\bnieve/i, /\bnevicat/i, /\bneve\b/i];
const SKIP_KEY = /area|region|location|sender|zone|count(y|ies)|city|place|url|link|web|instruction|^id$|friendly_name|icon|attribution|unit_of_measurement|device_class|entity_picture|state_class/i;
const LEVEL_QUIET = /^(vert|green)$/i;
const LEVEL_ON = /^(jaune|orange|rouge|yellow|red|amber)$/i;

/** Every piece of text an alert entity carries, hazard fields only. */
export function alertTexts(attrs, depth = 0, out = []){
  if (!attrs || typeof attrs !== "object" || depth > 3) return out;
  for (const [k, v] of Object.entries(attrs)) {
    if (SKIP_KEY.test(String(k))) continue;
    if (typeof v === "string") {
      const t = v.trim();
      if (LEVEL_QUIET.test(t)) continue;
      // Météo-France: {"Pluie-inondation": "Jaune"} — the KEY is the hazard.
      out.push(LEVEL_ON.test(t) ? String(k) : t);
    } else if (v && typeof v === "object") {
      alertTexts(v, depth + 1, out);
    }
  }
  return out;
}

export function textSaysRain(t){ return RAIN_WORDS.some(r => r.test(String(t || ""))); }
export function textSaysSnow(t){ return SNOW_WORDS.some(r => r.test(String(t || ""))); }

/** {rain, snow, platform, missing} from the warning source(s). */
export function activeWarning(cfg, states, entities){
  const st = states || {};
  const out = { rain: false, snow: false, platform: null, missing: false };
  const chosen = !!chosenWarning(cfg, st);
  for (const eid of warningEntities(cfg, st, entities)) {
    const s = st[eid];
    if (reading(s) === null) { if (chosen) out.missing = true; continue; }
    if (!alertActive(s)) continue;
    const texts = alertTexts(s.attributes || {});
    const rain = texts.some(textSaysRain), snow = texts.some(textSaysSnow);
    if (!rain && !snow) continue;
    const p = platformOf(eid, st, entities);
    if (snow && !out.snow) { out.snow = true; out.platform = p; }
    if (rain && !out.rain) { out.rain = true; if (!out.snow) out.platform = p; }
  }
  return out;
}

// The weather entity's word for a clear sky. A rain sensor that reads wet
// under one is wet from dew or frost: a binary rain sensor is a wet surface.
export const CLEAR_SKY = ["sunny", "clear-night", "partlycloudy"];
// What makes an on/off sensor out of something else (a gauge's rate, as a
// rule): its rain fell, so a clear sky never overrules it.
export const MADE_BY = ["template", "threshold", "bayesian"];
// An on/off rain sensor wet for longer than this, while the weather entity
// does not say it is wet, is stuck (rain_wet.py keeps when it turned wet).
export const STUCK_H = 3;
export const RAIN_STUCK_MS = STUCK_H * 60 * 60 * 1000;

/** A wet surface: an on/off rain sensor that no helper makes (MADE_BY), and
 *  not one the loaded registry does not know (a YAML template has no
 *  unique_id). Only these are overruled by a clear sky, or called stuck. */
function wetSurface(eid, entities){
  if (!String(eid || "").startsWith("binary_sensor.")) return false;
  const reg = entities && typeof entities === "object" ? entities : null;
  if (!reg) return true;
  const r = reg[eid];
  return r ? !MADE_BY.includes(r.platform) : Object.keys(reg).length === 0;
}

/** The weather entity's condition in lower case, or null: the chosen one,
 *  else the first (firstWeatherEntity). */
function conditionNow(cfg, states){
  const eid = (cfg && cfg.conditionEntity) || firstWeatherEntity(states);
  const v = reading(eid && states ? states[eid] : null);
  return v === null ? null : v.toLowerCase();
}

/** When the rain sensor turned wet (ms), if the Atlas ignores it as stuck,
 *  else null: a wet surface (wetSurface) reading wet, wet for more than
 *  RAIN_STUCK_MS by the backend's clock (cfg.rainWetSinceMs), while a weather
 *  entity has a reading that is neither wet (WET_CONDITIONS) nor a clear sky
 *  (CLEAR_SKY: that is dew, overruled already). With no weather entity, or no
 *  time from the backend, it is never stuck: the sensor is believed. */
export function rainSensorStuckSince(cfg, states, entities, nowMs){
  const s = cfg || {}, st = states || {};
  const since = s.rainWetSinceMs;
  if (!s.rainEntity || !wetSurface(s.rainEntity, entities)) return null;
  if (!Number.isFinite(since) || since <= 0 || !Number.isFinite(nowMs) || nowMs - since <= RAIN_STUCK_MS) return null;
  if (rainReading(st[s.rainEntity]) !== true) return null;
  const cond = conditionNow(s, st);
  if (cond === null || WET_CONDITIONS.includes(cond) || CLEAR_SKY.includes(cond)) return null;
  return since;
}

// ── THE decision (pure: settings + hass.states [+ hass.entities] + the time) ─
// {kind:"off"|"rain"|"snow", heavy, rim, source, warning, why, missing[], notes[]}
//   source   what made it wet (rain_sensor | condition), or none; when a
//            clear sky overruled the rain sensor, condition
//   warning  "warning:<platform>" when a warning made it heavy, else null
//   why      disabled | dry | overruled | stuck | no_source | wet
//   missing  configured entities that are missing or unavailable, or a rain
//            sensor that has stopped reporting (the warning one only while
//            wet: warnings are read only then)
//   notes    what was set aside on purpose (WEATHER_NOTE_KINDS)
export function decideAtlasWeather(cfg, states, entities, nowMs){
  const s = cfg || {};
  const st = states || {};
  const missing = [], notes = [];
  const off = (why, source) => ({ kind: "off", heavy: false, rim: false, source, warning: null, why, missing, notes });
  if (!s.enabled) return off("disabled", "none");
  if (s.warningEntity && !chosenWarning(s, st)) notes.push("warning_ignored");
  let wet = null, source = "none";
  if (s.rainEntity) {
    const r = rainReading(st[s.rainEntity]);
    if (r === null) missing.push("rain");
    else if (rainSensorStaleSince(s.rainEntity, st, entities, nowMs) !== null) { missing.push("rain"); notes.push("sensor_stale"); }
    else { wet = r; source = "rain_sensor"; }
  }
  const condEid = s.conditionEntity || firstWeatherEntity(st);
  const condSt = condEid ? st[condEid] : null;
  const condRaw = reading(condSt);
  const cond = condRaw === null ? null : condRaw.toLowerCase();
  if (s.conditionEntity && cond === null) missing.push("condition");
  if (wet === null && cond !== null) { wet = WET_CONDITIONS.includes(cond); source = "condition"; }
  if (wet === null) return off("no_source", "none");
  if (!wet) return off("dry", source);
  // A wet surface under a clear sky: dew or frost, not rain. A gauge (a
  // number) is never overruled: what it caught fell. Nor is an on/off one
  // made from something else (MADE_BY), or one the loaded registry does not
  // know (a YAML template has no unique_id).
  if (source === "rain_sensor" && CLEAR_SKY.includes(cond) && wetSurface(s.rainEntity, entities)) {
    notes.push("sensor_overruled");
    return off("overruled", "condition");
  }
  // Wet for hours while the weather entity says it is not: stuck, not rain.
  if (source === "rain_sensor" && rainSensorStuckSince(s, st, entities, nowMs) !== null) {
    notes.push("sensor_stuck");
    return off("stuck", "condition");
  }
  // A warning only ever makes it heavier, so warnings are read only while it
  // is wet — not a scan of every sensor on every dry poll.
  const warn = activeWarning(s, st, entities);
  if (warn.missing) missing.push("warning");
  const tC = cond === null ? null : temperatureC(condSt);
  // A snowfall warning forces snow; HA has no heavy-snow condition.
  const kind = (warn.snow || SNOW_CONDITIONS.has(cond) || (tC !== null && tC <= SNOW_AT_OR_BELOW_C)) ? "snow" : "rain";
  const byWarning = kind === "snow" ? warn.snow : warn.rain;
  const heavy = kind === "snow" ? warn.snow : (warn.rain || cond === "pouring");
  const plat = WARNING_PLATFORMS.includes(warn.platform) ? warn.platform : "other";
  return { kind, heavy, rim: kind === "snow" && heavy, source,
           warning: heavy && byWarning ? `warning:${plat}` : null, why: "wet", missing, notes };
}

/** The usage-report state name for what is drawn, or null. */
export function shownStateOf(v){
  if (!v || v.kind === "off") return null;
  return `${v.heavy ? "heavy" : "light"}_${v.kind}`;
}

// A reading that vanished (HA restarting, a sensor dropping off the network)
// is no signal, not "stopped raining": what was showing stays for a while
// instead of blinking out and back.
export const HOLD_MS = 120000;
export function holdVisual(shown, lastLiveMs, decision, nowMs){
  if (decision && decision.why === "no_source" && shown && shown.kind !== "off"
      && Number.isFinite(lastLiveMs) && nowMs - lastLiveMs < HOLD_MS) return shown;
  return { kind: decision ? decision.kind : "off", heavy: !!(decision && decision.heavy), rim: !!(decision && decision.rim) };
}

// ── Geometry: the floor plates the renderer drew ─────────────────────────────
// Read straight from buildIsoSVG's own output, so the mask is the drawing by
// construction: every <g data-role="floorslab" data-z> holds a plate's two
// visible sides and its top, in viewBox coordinates.
export function atlasPlatesFromSvg(svg){
  const s = String(svg || "");
  const vb = /<svg\b[^>]*\bviewBox="([^"]+)"/.exec(s);
  if (!vb) return null;
  const v = vb[1].trim().split(/[\s,]+/).map(Number);
  if (v.length !== 4 || v.some(n => !Number.isFinite(n)) || !(v[2] > 0) || !(v[3] > 0)) return null;
  const plates = [];
  for (const m of s.matchAll(/<g data-role="floorslab" data-z="([^"]*)"[^>]*>([\s\S]*?)<\/g>/g)) {
    const seen = new Set(), polys = [];
    for (const p of m[2].matchAll(/<polygon points="([^"]+)"/g)) {
      const key = p[1].trim();
      if (seen.has(key)) continue;
      seen.add(key);
      const pts = key.split(/\s+/).map(pair => pair.split(",").map(Number));
      if (pts.length >= 3 && pts.every(q => q.length === 2 && q.every(Number.isFinite))) polys.push(pts);
    }
    if (polys.length) plates.push({ z: Number(m[1]), polys });
  }
  return { viewBox: v, plates };
}

/** Plates whose every room and light is on an outdoor floor (a garden, a
 *  yard): rain falls on those. The fabric's own outside is on no plate. */
export function outdoorPlateLevels(frame, isOutdoor){
  const byZ = new Map();
  const add = (z, fid) => { if (!byZ.has(z)) byZ.set(z, []); byZ.get(z).push(!!isOutdoor(fid)); };
  for (const r of (frame && frame.rooms) || []) add(r.z, r.floor_id);
  for (const l of (frame && frame.lights) || []) add(l.z, l.floor_id);
  const out = new Set();
  for (const [z, flags] of byZ) if (flags.length && flags.every(Boolean)) out.add(z);
  return out;
}

/** The outline round some points (a convex hull, Andrew's monotone chain). */
export function hullOf(points){
  const P = [...(points || [])].filter(q => Array.isArray(q) && Number.isFinite(q[0]) && Number.isFinite(q[1]))
    .sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (P.length < 3) return [];
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [], upper = [];
  for (const q of P) { while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], q) <= 0) lower.pop(); lower.push(q); }
  for (let i = P.length - 1; i >= 0; i--) {
    const q = P[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], q) <= 0) upper.pop();
    upper.push(q);
  }
  const h = lower.slice(0, -1).concat(upper.slice(0, -1));
  return h.length >= 3 ? h : [];
}

/** Where each drawn level's metre origin lands on screen (frame.iso at
 *  0,0 per level), so a plate can be moved straight down to the one below:
 *  the screen alone cannot tell up from back in an isometric drawing. */
export function plateOffsets(frame){
  const out = new Map();
  if (!frame || typeof frame.iso !== "function") return out;
  for (const z of frame.levels || []) {
    const q = frame.iso(0, 0, z);
    if (Array.isArray(q) && Number.isFinite(q[0]) && Number.isFinite(q[1])) out.set(Number(z), q);
  }
  return out;
}

const isConvex = (P) => {
  let sign = 0;
  for (let i = 0; i < P.length; i++) {
    const a = P[i], b = P[(i + 1) % P.length], c = P[(i + 2) % P.length];
    const x = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
    if (Math.abs(x) < 1e-9) continue;
    if (sign && Math.sign(x) !== sign) return false;
    sign = Math.sign(x);
  }
  return true;
};

/** The space between two stacked floors is inside the house (the owner,
 *  2026-10-14: rain fell between the floors): each polygon of an indoor
 *  plate is swept straight down to the next indoor plate below it, so the
 *  column under every storey is masked and rain falls round the building,
 *  never between its storeys. Never one outline across separate polygons:
 *  a hull over both plates bridged the open air beside a smaller upper
 *  floor (an L or a U, a one-storey wing, a detached garage), and no rain
 *  fell there. A convex polygon swept is the hull of it and its moved copy;
 *  anything else is the polygon plus a quad per edge. Above the top floor
 *  nothing is drawn, so nothing is joined there, and nothing is joined
 *  across an outdoor plate (a garden drawn between two floors keeps its
 *  rain). plates: every plate drawn, {z, polys}; outdoorZ: theirs;
 *  offsets: plateOffsets(frame) (a level with no offset joins nothing). */
export function stackJoins(plates, outdoorZ, offsets){
  const outZ = outdoorZ instanceof Set ? outdoorZ : new Set();
  const off = offsets instanceof Map ? offsets : new Map();
  const up = [...(plates || [])].filter(p => p && Array.isArray(p.polys) && p.polys.length).sort((a, b) => a.z - b.z);
  const out = [];
  for (let i = 0; i + 1 < up.length; i++) {
    if (outZ.has(up[i].z) || outZ.has(up[i + 1].z)) continue;
    const lo = off.get(up[i].z), hi = off.get(up[i + 1].z);
    if (!lo || !hi) continue;
    const dx = lo[0] - hi[0], dy = lo[1] - hi[1];
    const mv = (q) => [q[0] + dx, q[1] + dy];
    for (const P of up[i + 1].polys) {
      if (isConvex(P)) {
        const h = hullOf([...P, ...P.map(mv)]);
        if (h.length) out.push(h);
        continue;
      }
      out.push(P);
      for (let k = 0; k < P.length; k++) {
        const a = P[k], b = P[(k + 1) % P.length];
        out.push([a, b, mv(b), mv(a)]);
      }
    }
  }
  return out;
}

const f1 = (n) => String(Math.round(n * 10) / 10);
const polyPts = (p) => p.map(q => `${f1(q[0])},${f1(q[1])}`).join(" ");

/** THE mask: an SVG image the size of the map. It must be an ALPHA mask — an
 *  inner <mask> leaves the image opaque everywhere and transparent over the
 *  plates. A plain black-and-white picture does not clip (both colours are
 *  opaque), and mask-mode:luminance is not there on older wall-tablet
 *  WebViews. gap: the feathered margin at every plate edge, viewBox units. */
export function buildWeatherMaskSvg(viewBox, polys, gap = 2){
  const [x, y, w, h] = viewBox;
  const g = Math.max(0.5, Number(gap) || 2);
  const box = `x="${x}" y="${y}" width="${w}" height="${h}"`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${x} ${y} ${w} ${h}" preserveAspectRatio="none">`
    + `<defs><filter id="f" x="-5%" y="-5%" width="110%" height="110%">`
    + `<feMorphology operator="dilate" radius="${g}"/><feGaussianBlur stdDeviation="${g}"/></filter>`
    + `<mask id="m" maskUnits="userSpaceOnUse" ${box}><rect ${box} fill="#fff"/>`
    + `<g fill="#000" filter="url(#f)">${(polys || []).map(p => `<polygon points="${polyPts(p)}"/>`).join("")}</g>`
    + `</mask></defs><rect ${box} fill="#fff" mask="url(#m)"/></svg>`;
}
const svgUrl = (svg) => `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;

// ── Colour ───────────────────────────────────────────────────────────────────
/** A Showcase theme's washStops colour (#fff Classic, #dceeff Cinematic
 *  Glass); white for anything without one. */
export function weatherColourOf(theme){
  const c = theme && Array.isArray(theme.washStops) && theme.washStops[0] && theme.washStops[0][1];
  return /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(String(c || "")) ? String(c) : "#fff";
}
function rgba(hex, a){
  let h = String(hex).slice(1);
  if (h.length === 3) h = h.split("").map(c => c + c).join("");
  const v = parseInt(h, 16);
  return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${a})`;
}

// ── Particles: repeating tiles, made once per seed ───────────────────────────
// Streaks are 1 px, a gradient from nothing up to the layer's maximum, no
// drop heads; flakes are soft baked-blur dots. Opacities are baked at 1.5x
// (the top of the strength range) and the overlay's own opacity brings them
// back down, so the strength setting never regenerates a tile. The rim, the
// ripples and the haze (styles.css) are baked the same way.
const BAKE = STRENGTH_MAX;
// Light rain and light snow must read from across the room on the wall
// panel: at the first spec's 11% drizzle the owner took a working overlay for
// a broken one (2026-10-04). Still one calm layer; heavy stays well above it.
// Rain is hairline streaks, short and many, falling fast on a slant; snow
// slow soft dots (2026-11-06: rain "falls to slowly … looks a lot
// like snow"). A tile is drawn once, so more streaks cost nothing per frame.
// Lighter since 2026-11-24 (the owner: "the rain still looks like snow ... make it more transparent"): every rain
// layer at 55% of its old opacity; the drizzle still well above the 11% that read as broken.
export const RAIN_LAYERS = [
  { id: "r0", tier: "base",  w: 240, h: 280, n: 52, len: 16, op: 0.22, width: 1,   dur: 0.62 },   // drizzle, ~8°
  { id: "r1", tier: "heavy", w: 200, h: 240, n: 70, len: 18, op: 0.14, width: 1,   dur: 0.46 },   // far sheet
  { id: "r2", tier: "heavy", w: 260, h: 300, n: 42, len: 28, op: 0.19, width: 1,   dur: 0.36 },   // mid
  { id: "r3", tier: "heavy", w: 320, h: 360, n: 20, len: 44, op: 0.23, width: 1.2, dur: 0.26 },   // near streaks
];
export const SNOW_LAYERS = [
  { id: "s0", tier: "base",  w: 240, h: 240, n: 34, rad: 1.3, op: 0.5,  blur: 0.35, dur: 26, sway: [7, 10] },
  { id: "s1", tier: "base",  w: 300, h: 300, n: 20, rad: 2.1, op: 0.6,  blur: 0.6,  dur: 17, sway: [5.5, 16] },
  { id: "s2", tier: "heavy", w: 260, h: 260, n: 40, rad: 1.1, op: 0.4,  blur: 0.4,  dur: 21, sway: [6.3, 12] },
  { id: "s3", tier: "heavy", w: 380, h: 380, n: 9,  rad: 2.8, op: 0.5,  blur: 1.3,  dur: 10, sway: [4.2, 24] },
];
const ALL_LAYERS = [...RAIN_LAYERS.map(l => ({ ...l, kind: "rain" })), ...SNOW_LAYERS.map(l => ({ ...l, kind: "snow" }))];

/** A Park–Miller generator: the same seed, the same tile, every time. */
export function seededRandom(seed){
  let s = (Math.abs(Math.floor(Number(seed) || 1)) % 2147483646) + 1;
  return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646;
}
export function rainTileSvg(L, colour, seed){
  const rnd = seededRandom(seed);
  let r = "";
  for (let i = 0; i < L.n; i++) {
    const x = (rnd() * L.w).toFixed(1), y = rnd() * L.h, l = L.len * (0.7 + rnd() * 0.6);
    const o = (Math.min(1, L.op * BAKE) * (0.55 + rnd() * 0.45)).toFixed(3);
    for (const yy of [y, y - L.h]) if (yy + l > 0 && yy < L.h)
      r += `<rect x="${x}" y="${yy.toFixed(1)}" width="${L.width}" height="${l.toFixed(1)}" fill="url(#g)" opacity="${o}"/>`;
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${L.w}" height="${L.h}"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">`
    + `<stop offset="0" stop-color="${colour}" stop-opacity="0"/><stop offset="1" stop-color="${colour}"/></linearGradient></defs>${r}</svg>`;
}
export function snowTileSvg(L, colour, seed){
  const rnd = seededRandom(seed);
  let r = "";
  for (let i = 0; i < L.n; i++) {
    const x = rnd() * L.w, y = rnd() * L.h, rr = L.rad * (0.6 + rnd() * 0.7);
    const o = (Math.min(1, L.op * BAKE) * (0.5 + rnd() * 0.5)).toFixed(3);
    for (const dx of [0, -L.w, L.w]) for (const dy of [0, -L.h, L.h]) {
      const X = x + dx, Y = y + dy;
      if (X > -8 && X < L.w + 8 && Y > -8 && Y < L.h + 8) r += `<circle cx="${X.toFixed(1)}" cy="${Y.toFixed(1)}" r="${rr.toFixed(2)}" opacity="${o}"/>`;
    }
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${L.w}" height="${L.h}"><defs><filter id="b" x="-50%" y="-50%" width="200%" height="200%">`
    + `<feGaussianBlur stdDeviation="${L.blur}"/></filter></defs><g fill="${colour}" filter="url(#b)">${r}</g></svg>`;
}
const _tiles = new Map();
/** {layerId: css url(...)} for one colour — generated once, then cached. */
export function weatherTiles(colour){
  const key = String(colour);
  if (_tiles.has(key)) return _tiles.get(key);
  const out = {};
  ALL_LAYERS.forEach((L, i) => {
    const seed = 7 + i * 101;
    out[L.id] = svgUrl(L.kind === "rain" ? rainTileSvg(L, key, seed) : snowTileSvg(L, key, seed));
  });
  _tiles.set(key, out);
  return out;
}

// ── The overlay ──────────────────────────────────────────────────────────────
const OFF = Object.freeze({ kind: "off", heavy: false, rim: false });
const FADE_IN_S = 3, FADE_OUT_S = 2.5, WIND_S = 6, RIM_S = 8, HAZE_S = 4;
const RIPPLES_LIGHT = 4, RIPPLES_HEAVY = 20;
// Wind: light rain a slant of 8° (snow near-vertical), 17° in heavy rain.
const angleOf = (v) => (v.kind === "snow" ? (v.heavy ? 9 : 3) : v.kind === "rain" ? (v.heavy ? 17 : 8) : 3);
const layerOn = (L, v) => v.kind === L.kind && (L.tier === "base" || v.heavy);
const same = (a, b) => a.kind === b.kind && !!a.heavy === !!b.heavy && !!a.rim === !!b.rim;

/** Can this browser clip an element with an image at all? No mask, no
 *  weather — an unmasked overlay would rain on every room. */
export function maskSupported(){
  const C = globalThis.CSS;
  if (!C || typeof C.supports !== "function") return true;
  try { return C.supports("mask-image", "url(#m)") || C.supports("-webkit-mask-image", "url(#m)"); }
  catch (_) { return true; }
}

const _slots = new Map();
/** One overlay per surface ("atlas" — the sidebar; "builder" — Mapping). */
export function atlasWeatherSlot(key){
  const k = String(key || "atlas");
  if (!_slots.has(k)) _slots.set(k, createSlot(k));
  return _slots.get(k);
}

function createSlot(slotKey){
  let root = null, parts = null;
  let maskKey = null, rimKey = null, colourKey = null, aspect = null;
  let shown = OFF, prev = OFF, since = -Infinity, lastLive = -Infinity;

  const detach = () => { try { if (root) root.remove(); } catch (_) { /* already gone */ } };

  function build(){
    const d = (cls) => { const n = document.createElement("div"); n.className = cls; return n; };
    root = d("lv-wx");
    root.setAttribute("aria-hidden", "true");
    const haze = d("lv-wx-haze");
    const tilt = d("lv-wx-tilt");
    const layers = {};
    ALL_LAYERS.forEach((L, i) => {
      const layer = d("lv-wx-layer");
      // A wall (--wall-px, its drawing against 1080p's; 1 anywhere else) draws
      // the same rain bigger, so a streak reads as it does on a 1080p screen.
      layer.style.setProperty("--tw", `calc(${L.w}px * var(--wall-px, 1))`);
      layer.style.setProperty("--th", `calc(${L.h}px * var(--wall-px, 1))`);
      let host = layer;
      if (L.sway) { host = d("lv-wx-sway"); host.appendChild(layer); }
      host.style.display = "none";
      tilt.appendChild(host);
      layers[L.id] = { L, host, layer, phase: seededRandom(31 + i * 7)() * L.dur };
    });
    const ripples = d("lv-wx-ripples");
    const rp = [];
    const rnd = seededRandom(97);
    for (let i = 0; i < RIPPLES_HEAVY; i++) {
      const e = d("lv-wx-rp");
      const place = () => {
        e.style.left = `${(Math.random() * 100).toFixed(2)}%`;
        e.style.top = `${(8 + Math.random() * 90).toFixed(2)}%`;
      };
      e.style.left = `${(rnd() * 100).toFixed(2)}%`;
      e.style.top = `${(8 + rnd() * 90).toFixed(2)}%`;
      // Rounded once: the CSS duration and the clock's phase (paintLayers)
      // must use the very same period.
      const dur = Math.round((1.1 + rnd() * 0.4) * 100) / 100, off = rnd() * 1.25;
      // A new place each time the ring finishes; the mask drops any that
      // land on a plate. The listener lives and dies with this element.
      e.addEventListener("animationiteration", place);
      ripples.appendChild(e);
      rp.push({ e, dur, off });
    }
    const rim = d("lv-wx-rim");
    root.appendChild(haze); root.appendChild(tilt); root.appendChild(ripples); root.appendChild(rim);
    parts = { haze, tilt, layers, ripples, rp, rim };
    // A fade-out that has run its course takes its layer out of the
    // compositor (and the whole overlay out of the page once the weather
    // stopped), rather than leaving invisible layers falling until the next
    // re-render — which, in the builder, may be a long way off. One listener
    // on this one persistent element, never re-added.
    root.addEventListener("animationend", (e) => {
      try {
        if (!e || e.animationName !== "lv-wx-out") return;
        if (shown.kind === "off") { detach(); return; }
        const t = e.target;
        if (!t || !t.style || t.style.opacity !== "0") return;
        if (t.classList && t.classList.contains("lv-wx-layer")) {
          const host = t.parentNode && t.parentNode.classList && t.parentNode.classList.contains("lv-wx-sway") ? t.parentNode : t;
          host.style.display = "none";
        } else if (t === parts.ripples || t === parts.rim) t.style.display = "none";
      } catch (_) { /* tidy-up only */ }
    });
  }

  // `fade`: in | out | null — as a one-shot animation anchored to when the
  // change happened, so a re-render mid-fade carries on where it was.
  const fadeAnim = (fade, elapsed, dur) => (fade ? `lv-wx-${fade} ${dur}s ease ${(-elapsed).toFixed(2)}s both` : "");
  function paintLayers(nowMs){
    const t = nowMs / 1000, elapsed = Math.max(0, (nowMs - since) / 1000);
    for (const { L, host, layer, phase } of Object.values(parts.layers)) {
      const on = layerOn(L, shown), was = layerOn(L, prev);
      let fade = null;
      if (on && !was && elapsed < FADE_IN_S) fade = "in";
      else if (!on && was && elapsed < FADE_OUT_S) fade = "out";
      else if (!on) { host.style.display = "none"; continue; }
      host.style.display = "block";
      // The fall's phase is the clock's, so the new stage picks up the
      // streaks where the old one left them.
      const fall = `lv-wx-fall ${L.dur}s linear ${(-((t + phase) % L.dur)).toFixed(3)}s infinite`;
      const fd = fade === "in" ? FADE_IN_S : FADE_OUT_S;
      layer.style.animation = fade ? `${fall}, ${fadeAnim(fade, elapsed, fd)}` : fall;
      layer.style.opacity = on ? "1" : "0";
      if (L.sway) {
        const [sd, sa] = L.sway;
        host.style.setProperty("--sa", `${sa}px`);
        host.style.animation = `lv-wx-sway ${sd}s ease-in-out ${(-((t + phase) % (2 * sd))).toFixed(3)}s infinite alternate`;
      }
    }
    // Wind eases between angles over 6 s; speed never changes (that jumps).
    const a0 = angleOf(prev), a1 = angleOf(shown);
    parts.tilt.style.setProperty("--a0", `${a0}deg`);
    parts.tilt.style.setProperty("--a1", `${a1}deg`);
    parts.tilt.style.animation = a0 !== a1 && elapsed < WIND_S ? `lv-wx-wind ${WIND_S}s ease-in-out ${(-elapsed).toFixed(2)}s both` : "none";
    // Haze: heavy only, a faint cool edge.
    const hazeOn = !!shown.heavy, hazeWas = !!prev.heavy;
    parts.haze.style.opacity = hazeOn ? "1" : "0";
    parts.haze.style.animation = hazeOn !== hazeWas && elapsed < HAZE_S ? fadeAnim(hazeOn ? "in" : "out", elapsed, HAZE_S) : "none";
    // Ripples: rain only, 4 at a time light, ~20 heavy. Pro only (CSS .still).
    const rpOn = shown.kind === "rain", rpWas = prev.kind === "rain";
    parts.ripples.style.display = rpOn || (rpWas && elapsed < FADE_OUT_S) ? "block" : "none";
    parts.ripples.style.opacity = rpOn ? "1" : "0";
    parts.ripples.style.animation = rpOn !== rpWas && elapsed < FADE_IN_S ? fadeAnim(rpOn ? "in" : "out", elapsed, rpOn ? FADE_IN_S : FADE_OUT_S) : "none";
    const n = shown.heavy || (!rpOn && prev.heavy) ? RIPPLES_HEAVY : RIPPLES_LIGHT;
    // Each ring's phase is the clock's too: the overlay is re-inserted on
    // every poll, and a fixed delay would cut every ring back to the same
    // moment every few seconds.
    parts.rp.forEach(({ e, dur, off }, i) => {
      e.style.display = i < n ? "block" : "none";
      e.style.animation = `lv-wx-ripple ${dur}s ease-out ${(-((t + off) % dur)).toFixed(3)}s infinite`;
    });
    // The snow rim builds over ~8 s along the outside of the plates.
    const rimOn = !!shown.rim, rimWas = !!prev.rim;
    parts.rim.style.display = rimOn || (rimWas && elapsed < FADE_OUT_S) ? "block" : "none";
    parts.rim.style.opacity = rimOn ? "1" : "0";
    parts.rim.style.animation = rimOn !== rimWas ? (rimOn ? (elapsed < RIM_S ? fadeAnim("in", elapsed, RIM_S) : "none")
      : fadeAnim("out", elapsed, FADE_OUT_S)) : "none";
  }

  /** Line the overlay up with the drawing: the same width (the zoom, as a
   *  percentage of the stage, exactly as applyZoom sizes the SVG — capped
   *  where styles.css caps the SVG), the same centring, and the drawing's own
   *  aspect. styles.css turns these into a width, a padding-top and the same
   *  negative margin-top, all in % of the stage width, so the overlay sits
   *  over the SVG in flow, pans with it natively and adds nothing to the
   *  scroll area. */
  // width: the drawing's own CSS width when it isn't a plain percentage (a
  // wall fits the house both ways), so the rain covers exactly the drawing.
  function fit(zoom, centred, width){
    if (!root || !aspect) return;
    const zp = Math.round((Number(zoom) || 1) * 100);
    root.style.setProperty("--wxz", width || `${zp}%`);
    root.style.setProperty("--wxa", aspect.toFixed(6));
    root.style.marginLeft = centred ? "auto" : "0";
    root.style.marginRight = centred ? "auto" : "0";
    // The tilted field must still cover the whole drawing at the steepest
    // wind (17°; sized for 20°), whatever its shape — a four-storey stack
    // is three times taller than wide, a bungalow wider than tall.
    const s = Math.sin(20 * Math.PI / 180), c = Math.cos(20 * Math.PI / 180), a = aspect;
    const lr = Math.max(10, Math.ceil(((s * a + c - 1) / 2) * 100) + 5);
    const tb = Math.max(10, Math.ceil(((s + c * a - a) / (2 * a)) * 100) + 5);
    root.style.setProperty("--wxlr", `${lr}%`);
    root.style.setProperty("--wxtb", `${tb}%`);
  }

  return {
    get element(){ return root; },
    get shown(){ return shown; },
    fit,
    detach(){ detach(); },
    /** Mount into a freshly built stage. Never throws: any failure is
     *  counted and the Atlas simply has no weather.
     *  p = {settings, states, entities, svg, animate, colour, outdoorZ,
     *       zoom, centred, stageWidth, telemetry, nowMs} */
    attach(isoDiv, p){
      const send = p && p.telemetry;
      const err = (k) => countWeatherOnce(`weather_error:${k}`, send);
      try {
        const cfg = p && p.settings;
        if (!cfg || !cfg.enabled) { shown = prev = OFF; since = -Infinity; detach(); return false; }
        const now = Number.isFinite(p.nowMs) ? p.nowMs : Date.now();
        let d;
        try { d = decideAtlasWeather(cfg, p.states || {}, p.entities, now); }
        catch (_) { err("decision"); detach(); return false; }
        // A chosen entity that no longer exists: deleted or renamed, so the
        // setting points at nothing. Unavailable is a sensor dropping off
        // for a while (a restart, the network), and one still in the entity
        // registry has only not loaded yet (Home Assistant starting): no
        // error. A fallback, where there is one, still draws: the one kind
        // that need not mean "no weather".
        const has = (o, e) => !!o && Object.prototype.hasOwnProperty.call(o, e);
        if ([cfg.rainEntity, cfg.conditionEntity, cfg.warningEntity]
          .some(e => e && !has(p.states, e) && !has(p.entities, e))) err("source");
        countWeatherOnce(`weather_source:${d.source}`, send);
        if (d.warning) countWeatherOnce(`weather_source:${d.warning}`, send);
        for (const n of d.notes || []) countWeatherOnce(`weather_note:${n}`, send);
        if (d.why !== "no_source") lastLive = now;
        const v = holdVisual(shown, lastLive, d, now);
        if (!same(v, shown)) { prev = shown; shown = v; since = now; }
        const fadingOut = shown.kind === "off" && prev.kind !== "off" && (now - since) / 1000 < FADE_OUT_S;
        if (shown.kind === "off" && !fadingOut) { detach(); return false; }
        if (!maskSupported()) { err("mask_unsupported"); detach(); return false; }
        // Geometry → mask, only when the drawing's plates or frame changed.
        let geo = null;
        try { geo = atlasPlatesFromSvg(p.svg); } catch (_) { geo = null; }
        if (!geo) { err("mask_build"); detach(); return false; }
        const outZ = p.outdoorZ instanceof Set ? p.outdoorZ : new Set();
        // The indoor plates and the space between each and the next one up.
        const polys = [...geo.plates.filter(pl => !outZ.has(pl.z)).flatMap(pl => pl.polys), ...stackJoins(geo.plates, outZ, p.plateOffsets)];
        // ~3 px of feathered gap at every wall, whatever the zoom: the
        // stage's width in screen px over the viewBox's width in units.
        const ppu = Math.max(0.2, ((Number(p.stageWidth) || globalThis.innerWidth || 1000) * (Number(p.zoom) || 1)) / geo.viewBox[2]);
        const gap = Math.max(0.5, Math.min(10, Math.round((3 / ppu) * 2) / 2));
        if (!root) {
          try { build(); } catch (_) { err("mount"); root = null; parts = null; return false; }
        }
        // A hex colour or white: it is written into SVG markup below.
        const colour = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(String(p.colour || "")) ? String(p.colour) : "#fff";
        const mk = `${geo.viewBox.join(",")}|${gap}|${polys.map(polyPts).join(";")}`;
        if (mk !== maskKey) {
          let url = null;
          try { url = svgUrl(buildWeatherMaskSvg(geo.viewBox, polys, gap)); } catch (_) { url = null; }
          if (!url) { err("mask_build"); detach(); return false; }
          root.style.setProperty("-webkit-mask-image", url);
          root.style.setProperty("mask-image", url);
          maskKey = mk;
        }
        aspect = geo.viewBox[3] / geo.viewBox[2];
        const rk = `${mk}|${colour}`;
        if (rk !== rimKey) {
          const [x, y, w, h] = geo.viewBox;
          const sw = (12 / ppu).toFixed(2), bl = (3.5 / ppu).toFixed(2), fid = `lvwx-rb-${slotKey}`;
          parts.rim.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${x} ${y} ${w} ${h}" preserveAspectRatio="none" width="100%" height="100%">`
            + `<defs><filter id="${fid}" x="-5%" y="-5%" width="110%" height="110%"><feGaussianBlur stdDeviation="${bl}"/></filter></defs>`
            + `<g filter="url(#${fid})" fill="none" stroke="${colour}" stroke-opacity="${(0.38 * BAKE).toFixed(3)}" stroke-width="${sw}" stroke-linejoin="round">`
            + polys.map(q => `<polygon points="${polyPts(q)}"/>`).join("") + `</g></svg>`;
          rimKey = rk;
        }
        if (colour !== colourKey) {
          let tiles = null;
          try { tiles = weatherTiles(colour); } catch (_) { tiles = null; }
          if (!tiles) { err("tiles"); detach(); return false; }
          for (const { L, layer } of Object.values(parts.layers)) layer.style.backgroundImage = tiles[L.id];
          root.style.setProperty("--rp", rgba(colour, Math.min(1, 0.55 * BAKE)));
          colourKey = colour;
        }
        const k = Number(cfg.strength);
        root.style.opacity = String(Math.round(((Number.isFinite(k) ? k : 1) / BAKE) * 1000) / 1000);
        // Free, and prefers-reduced-motion: the same weather, still — no
        // motion of any kind, no ripples.
        const still = !p.animate || prefersStill();
        root.classList.toggle("still", still);
        paintLayers(now);
        // Out of the old stage (a removed element's animations restart —
        // the anchored delays above are what keep them continuous), into
        // the new one, right after the SVG. A stage kept from the last tick
        // (the sidebar's kept card) keeps it where it is.
        if (!isoDiv || root.parentNode !== isoDiv) {
          detach();
          isoDiv.appendChild(root);
        }
        fit(p.zoom, p.centred);
        const st = shownStateOf(shown);
        if (st) countWeatherOnce(`weather_shown:${st}`, send);
        if (st && still) countWeatherOnce("weather_shown:still", send);
        return true;
      } catch (_) {
        err("mount");
        detach();
        return false;
      }
    },
    // Tests: where the slot believes it is.
    _state(){ return { shown, prev, since, lastLive, maskKey, colourKey }; },
  };
}
export function _resetWeatherSlotsForTests(){ for (const s of _slots.values()) s.detach(); _slots.clear(); _tiles.clear(); }
