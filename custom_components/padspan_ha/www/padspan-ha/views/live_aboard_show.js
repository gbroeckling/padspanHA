// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard's ⋯ list, "Show on this screen" (2026-11-05): a small ⋯
// beside the compass, on every screen (the wall too), opens a checklist of
// everything the 3D house draws, grouped, each ticked on or off for this
// screen only.
//
//   this screen  every tick is this browser's, per screen (prefs, the
//                view's own store, as its saved views are); an item never
//                changed follows the house's own setting, and the list never
//                writes one. "Back to house defaults" forgets them all.
//   alarms       leak, smoke, CO and gas, and their ring and pill, are in
//                the list ticked and greyed: always shown
//   not set up   an item this house hasn't made ready (no weather source
//                for rain, no receivers placed, people off for the house…)
//                stays in the list with one friendly line and one tap to
//                where it is set up; ready, it never says so
//   people       a screen can hide people (and tags), never show them for
//                the house: off for the house, the line takes an
//                administrator to the switch (Views ▾, or View ▾ on a phone → Show people, where
//                it is switched while Live Aboard is on) and tells anyone
//                else an administrator turns it on there
//   hidden       not drawn at all, costing nothing; the view draws again
//                only when the list changes, never on a poll because of it
//   a wall       (?kiosk=1) nothing in the list leaves the page: a line not
//                set up says where to set it up from another screen
//                (2026-11-07: a link there left the wall on the main panel)
//
// The view (live_aboard.js) works out what each tick hides and what is ready;
// this file holds the list, the prefs, the opt-in report's words and the
// dropdown itself. Imports nothing: the view and the house module read it.

// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// What is not the 3D view's own (the panel's modules: its words, the Atlas's code, the cards it shares) is asked for
// under the page's stamp, never this view's &retry=n: after a failed download only the 3D view's own files are
// asked for again, and the page keeps one copy of the rest (lights_map.js _laLoad).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, currentLanguage } = await import(`./i18n.js${_shared}`)
  .catch(() => ({ t: _fill, currentLanguage: () => "en" }));

/** The groups, in the order they are listed. */
export const SHOW_GROUPS = [
  ["lights", "Lights"], ["motion", "Motion and sensors"], ["openings", "Doors, windows and locks"],
  ["tracked", "People and tracking"], ["house", "The house"], ["look", "Weather and look"],
];

/**
 * Every line of the list. key: its name in the prefs and the report (never
 * changed once shipped); words: what people call it; hint: what it hides;
 * brief: one short line a wall keeps under a line that changes what a tap
 * does, or whose name doesn't say what it does (a wall drops every hint);
 * link: where it is set up or placed (the host's goTo); always: never
 * hidden (alarms); later: a line a later piece wires (left out until then).
 */
// i18n context: homes
export const SHOW_ITEMS = [
  { key: "lights", group: "lights", get words() { return t("Lights"); }, get hint() { return t("Ceiling lights, pots, pendants, lamps: every light that isn't a strip or a fan"); }, link: "place" },
  { key: "glow", group: "lights", get words() { return t("Light glow"); }, get hint() { return t("The pool, glow and wash a light that is on throws (the bulbs stay)"); } },
  { key: "strips", group: "lights", get words() { return t("LED strips"); }, get hint() { return t("Strips, coves, valances, under-cabinet and TV lights"); }, link: "place" },
  { key: "fans", group: "lights", get words() { return t("Ceiling fans"); }, get hint() { return t("Fans and their blades"); }, link: "place" },
  // The scene row under the map (scene_row.js): on wherever the house has a
  // scene or a one-floor preset; not set up, the line opens Home Assistant's
  // new-scene editor (an administrator's, never on a wall).
  { key: "scenes", group: "lights", get words() { return t("Scene row"); }, get hint() { return t("The lighting scenes under the map: tap one to run it, again to turn it off"); }, link: "scene_new", flat: true },
  // Not a drawing: a tap on a light or an LED strip switches it, in 3D and on the flat Map
  // (live_aboard_use.js tapSwitch, lights_map.js wireUseSurface). On unless a screen unticks it
  // (a wall in a busy room). The Atlas tab and its walls only (live_aboard.js showRows: mapOnly).
  { key: "light_taps", group: "lights", get words() { return t("Tap a light to switch it"); }, get hint() { return t("Here and on the flat Map. Off: a tap on a light switches nothing on this screen; holding still opens its controls"); }, get brief() { return t("Off: a tap switches no light here"); }, flat: true },
  // Not a drawing either: what a tap lands on (live_aboard.js buttonsOn). Every light of the floors showing is a button
  // of one size on screen, and a tap anywhere else in a room opens the room's sheet. Off unless a screen ticks it (a
  // wall read from across a room); the 3D look on the Atlas tab and its walls only, and only while taps switch lights.
  { key: "light_buttons", group: "lights", get words() { return t("Lights as buttons"); }, get hint() { return t("Each light is a round button you can see and hit from across the room; buttons that overlap list their lights. A tap anywhere else in a room opens that room's lights. Holding a sensor still opens it"); }, get brief() { return t("Each light a round button, easy to hit"); }, dflt: false },
  // The Test emergency lighting button at the map's top right (lights_panel.js _emergencyOverlay; the owner, 2026-11-30:
  // "an option in the pulldown to turn off the emergency lights button"). On unless a screen unticks it; offered only where
  // the button shows for the house (host.roomLines). Hidden only while idle: a running test always shows, so it can be ended.
  { key: "emergency_button", group: "lights", get words() { return t("Test emergency lighting button"); }, get hint() { return t("The Test emergency lighting button at the map's top right. Off: hidden on this screen while no test runs; a running test always shows, so it can be ended"); }, flat: true },
  // Not a drawing either (live_aboard.js roomSwitchOn; 2026-11-14: lights "close to useless" in the 3D look: an
  // unlit fixture is a dark dot in a dark house, and people want a room's lights, seldom one light). A room's floor is
  // the switch for its lights, and a touch lights the house up so it can be seen. Off unless a screen ticks it.
  { key: "room_switch", group: "lights", get words() { return t("Rooms as light switches"); }, get hint() { return t("Tap a room's floor: its lights go on or off together. Hold: the room's list. Hold, then drag up or down: dims the room. At night the first touch lights the house up for 20 seconds so everything can be seen"); }, get brief() { return t("A tap on a room's floor switches its lights"); }, dflt: false },
  { key: "motion_sensors", group: "motion", get words() { return t("Motion sensors"); }, get hint() { return t("The sensors on the walls and their markers"); }, link: "place" },
  { key: "motion_rooms", group: "motion", get words() { return t("Motion in rooms"); }, get hint() { return t("A room's floor glowing after motion, and the Motion chip"); } },
  { key: "motion_reach", group: "motion", get words() { return t("Motion reach"); }, get hint() { return t("The patch of floor a sensor sees, shown on a trigger or a tap"); } },
  // Ripple's radio links (ripple_links.js, ripple.py; #108): on the flat Map a line between the two switches of each
  // Ripple link, bright while it senses motion. Offered only where the host hands it (roomLines: Ripple read for the
  // house); the flat Map's only (Live Aboard's list leaves it out). Per screen, off unless ticked.
  { key: "ripple_links", group: "motion", get words() { return t("Ripple's radio links"); }, get hint() { return t("A line on the map between the two switches of each Ripple link, bright while it senses motion; dashed where a switch isn't placed and stands at a point inside its room"); }, link: "place", flat: true, dflt: false },
  { key: "readouts", group: "motion", get words() { return t("Temperature and air"); }, get hint() { return t("The chips under room names: temperature, humidity, air"); }, link: "place" },
  // Thermostats in a room's sheet or panel (room_controls.js; the owner, 2026-11-26: "Thermostats in climate and air
  // quality"): the Climate map add-on's, offered only where the host has it (roomLines). Per screen, off unless ticked.
  { key: "room_climate", group: "motion", get words() { return t("Thermostats"); }, get hint() { return t("Each thermostat in the room's panel with − and + for its setpoint (or heat to and cool to), and the room's temperature and humidity"); }, flat: true, dflt: false },
  { key: "alarms", group: "motion", get words() { return t("Leak, smoke, CO and gas alarms"); }, get hint() { return t("Always shown, with their ring and pill"); }, always: true, link: "place" },
  { key: "doors", group: "openings", get words() { return t("Doors"); }, get hint() { return t("Every door leaf; the doorway stays open"); }, link: "walls" },
  { key: "windows", group: "openings", get words() { return t("Windows"); }, get hint() { return t("Every pane; the opening stays"); }, link: "walls" },
  { key: "covers", group: "openings", get words() { return t("Garage doors and gates"); }, get hint() { return t("Doors that follow a cover in Home Assistant"); }, link: "walls" },
  { key: "locks", group: "openings", get words() { return t("Locks"); }, get hint() { return t("Lock markers, and an unlocked door's red glow"); }, link: "place" },
  // Shades in a room's sheet or panel (room_controls.js; the owner, 2026-11-26: "Shades should go with doors and
  // Windows"): everyone's, offered where the host hands them (roomLines). Per screen, off unless ticked.
  { key: "room_shades", group: "openings", get words() { return t("Shades"); }, get hint() { return t("Open, Stop and Close for the room's blinds and shades in the room's panel"); }, flat: true, dflt: false },
  { key: "railings", group: "openings", get words() { return t("Railings"); }, get hint() { return t("Deck rails, stair rails and the rails on open edges"); }, link: "walls" },
  { key: "radios", group: "tracked", get words() { return t("Receivers (radios)"); }, get hint() { return t("The Bluetooth receivers (scanners) where they are placed"); }, link: "receivers" },
  // People and tags are switched for the house in Views ▾ while Live Aboard is on (settings.js says so): no Settings link.
  { key: "tags", group: "tracked", get words() { return t("Beacons and tags"); }, get hint() { return t("Every tag PadSpan places, with its name"); } },
  { key: "people", group: "tracked", get words() { return t("People"); }, get hint() { return t("Each person where their phone or tag is"); } },
  { key: "trails", group: "tracked", get words() { return t("Trails, last 30 min"); }, get hint() { return t("Where each person and tag went in the last half hour"); } },
  { key: "codes", group: "tracked", get words() { return t("Device codes"); }, get hint() { return t("The small code chips beside devices"); }, get brief() { return t("The small code chips beside devices"); }, link: "place" },
  { key: "furniture", group: "house", get words() { return t("Furniture"); }, get hint() { return t("Every piece placed in Furnish"); }, link: "furnish" },
  { key: "devices", group: "house", get words() { return t("Devices in furniture"); }, get hint() { return t("Pieces that are a device (a TV, a washer): their screens and lights"); }, link: "furnish" },
  // A phone's room scan (views/rough_plan.js) knows where the furniture stood that day. Never pieces the person placed:
  // a faint guide, read beside the 3D file (house3d_get's scan_pieces), in 3D and on the flat Map. Off unless a screen
  // ticks it (owner, 2026-11-16: "an option in the pulldown, normally off").
  { key: "scan_furniture", group: "house", get words() { return t("Furniture from scans"); }, get hint() { return t("Where the furniture stood when a phone scanned the floor: a faint guide, not pieces you placed"); }, get brief() { return t("A faint guide from a phone's room scan"); }, flat: true, dflt: false },
  { key: "stairs", group: "house", get words() { return t("Stairs"); }, get hint() { return t("The flights (the opening in the floor stays)"); }, link: "furnish" },
  { key: "room_names", group: "house", get words() { return t("Room names"); }, get hint() { return t("Each room's name on its floor"); }, link: "rooms" },
  { key: "room_outlines", group: "house", get words() { return t("Room outlines"); }, get hint() { return t("The coloured line round each room"); }, link: "rooms" },
  // Not a drawing: how the rooms by name are offered (live_aboard_rooms.js). Off unless a screen ticks it (owner,
  // 2026-11-19: less on screen): one Rooms ▾ everywhere; ticked, a wide screen has every room in a row along the top.
  // Listed only where the row can show (not a narrow screen, not a wall: live_aboard.js showRows).
  { key: "room_row", group: "house", get words() { return t("Room chips along the top"); }, get hint() { return t("Every named room as a button in a row along the top, instead of one Rooms ▾ button"); }, link: "rooms", dflt: false },
  { key: "floor_outlines", group: "house", get words() { return t("Floor outlines"); }, get hint() { return t("The faint line round each floor"); }, link: "la3d" },
  // The flat Map's (lights_map.js focusAlone): with one floor chosen it is drawn alone, as big as the screen,
  // unless this is ticked. Off unless ticked (dflt: false, the house's own for every house).
  { key: "other_floors", group: "house", get words() { return t("Other floors, faded"); }, get hint() { return t("On the flat Map with one floor chosen: the other floors stay, faded. Off: the chosen floor fills the screen"); }, flat: true, dflt: false },
  // Edgecut (the owner, 2026-11-24): the rooms fill the screen edge to edge, the house running off it the other way (the
  // flat Map, lights_map.js and atlas_fit.edgeZoom; the 3D look, live_aboard_edgecut.js, and its Views ▾). Lights and
  // buttons out at an edge are cut with it. Per screen, off unless ticked.
  { key: "edgecut", group: "house", get words() { return t("Edgecut"); }, get hint() { return t("The rooms fill the screen edge to edge: the house's outer edges, and on a stack of floors the top and bottom ones, run off the screen"); }, get brief() { return t("The rooms fill the screen edge to edge"); }, flat: true, dflt: false },
  // Puzzle pieces (the owner, 2026-12-07: "takes what you had before you reverted, but to a new level. Use every trick in
  // the book to use up all the screen space"): on the flat Map (lights_map.js, atlas_fit.puzzleLayout) every floor a piece
  // the shape of its rooms, the house turned and the pieces fitted together to fill the screen. Per screen, off unless ticked.
  { key: "puzzle", group: "house", get words() { return t("Puzzle pieces"); }, get hint() { return t("The flat map's floors as pieces the shape of their rooms, turned and fitted together to fill the whole screen, every room in sight"); }, get brief() { return t("The floors fitted together to fill the screen"); }, flat: true, dflt: false },
  // Energy (energy_map.js; the owner, 2026-11-26), the Energy add-on's, offered only where the host has it on for the
  // house (roomLines: Settings → Atlas → Energy turned on): on the flat Map a room's watts beside its name and a placed
  // device's watts, and the room's sheet or panel gains its Energy. Per screen, off unless ticked.
  { key: "energy", group: "house", get words() { return t("Energy"); }, get hint() { return t("A room's watts beside its name, a device's watts on the map, and Energy in the room's panel: watts now, kWh and cost today"); }, flat: true, dflt: false },
  // Audio (room_controls.js; the owner, 2026-11-25: "In the pulldown where you have room controls, that should say
  // audio!!! And the setup card for audio should be accessible there"; the key stays room_controls, so the ticks kept
  // and the report go on): on the flat Map a speaker beside the name of a room whose player is on, and the room's
  // sheet or panel gains its audio (its shades and thermostats are lines of their own: room_shades, room_climate). Per screen, off unless ticked. Its Set up › opens the
  // matching card over the map, ticked or not (audio_setup, an administrator's).
  { key: "room_controls", group: "house", get words() { return t("Audio"); }, get hint() { return t("Each room's players in its panel: on and off, volume, mute, source, sound mode and tone, play, pause and skip, sharing with other rooms, and Room off; a speaker beside a room's name while one plays"); }, link: "audio_setup", flat: true, dflt: false },
  // The robot vacuum's card at the map's lower right (robovac_atlas.js; the owner, 2026-11-27): its status, battery and
  // cleaning presets, "Full house" first; anyone at the screen starts one (only Full house asks, 2026-12-04; rooms picked,
  // then Go). The Robot vacuum add-on's, offered only where the host hands it (roomLines). Per screen, off unless ticked
  // (the owner, 2026-11-30: "Too cluttery to have that full card showing all the time"; the round button opens the rest).
  { key: "robot_vacuum", group: "house", get words() { return t("Robovac"); }, get hint() { return t("Its status, battery, rooms and cleaning presets in the map's lower right corner; anyone at this screen can start a clean (Full house asks first)"); }, flat: true, dflt: false },
  // The robot's round button in the map's lower right corner, as the emergency button is at the top right (the owner,
  // 2026-11-30: "it's the robovac button i wanted to be able to turn off in the pull down"): it opens the robot's full
  // card. Offered where the host hands it (roomLines: the house has the robot, for an administrator). Per screen, shown
  // until a screen unticks it, walls included.
  { key: "robot_button", group: "house", get words() { return t("Robovac button"); }, get hint() { return t("The round robovac button in the map's lower right corner: it opens the robovac's full card, with its controls, presets, map and all its settings"); }, flat: true },
  // Walls: Glass (live_aboard.js): the walls Cut takes away stand as tinted glass, the far ones solid. The same choice
  // as Glass and Cut under Walls on this screen. Off unless a screen ticks it (Cut, as ever).
  { key: "glass_walls", group: "house", get words() { return t("Glass walls"); }, get hint() { return t("The walls between you and the rooms show as see-through glass instead of being cut away (Walls: Glass)"); }, dflt: false },
  { key: "roof", group: "house", get words() { return t("Roof"); }, get hint() { return t("The roof, seen from outside (the Roof button too)"); } },
  { key: "rain", group: "look", get words() { return t("Rain and snow"); }, get hint() { return t("Rain and snow falling round the house"); }, link: "weather" },
  { key: "theme", group: "look", get words() { return t("Theme colours"); }, get hint() { return t("Off: the Classic look on this screen"); }, link: "showcase" },
  { key: "forest", group: "look", get words() { return t("West Coast Forest trees"); }, get hint() { return t("The trees round the house"); }, link: "showcase" },
  // The visitors' card at the map's lower left (atlas_visitors.js): a line of the regrouped Atlas's only (views/atlas_homes.js,
  // This screen → Cards and buttons; homes: never listed by rowsOf, so neither ⋯ list shows it). On unless a screen unticks it.
  { key: "visitors", group: "house", get words() { return t("Visitors"); }, get hint() { return t("Who is visiting now, and the room each is in, at the map's lower left"); }, flat: true, homes: true },
];
const BY_KEY = new Map(SHOW_ITEMS.map(it => [it.key, it]));
// The groups' names in the panel's language (SHOW_GROUPS stays the English list).
const GROUP_WORDS = { lights: () => t("Lights"), motion: () => t("Motion and sensors"), openings: () => t("Doors, windows and locks"),
  tracked: () => t("People and tracking"), house: () => t("The house"), look: () => t("Weather and look") };
/** The lines the flat Map honours too (lights_map.js flatShow): the only ones its own ⋯ list shows. */
export const FLAT_KEYS = SHOW_ITEMS.filter(it => it.flat).map(it => it.key);
/** The lines a person can tick (not the alarms, not a line still to come). */
export const SHOW_KEYS = SHOW_ITEMS.filter(it => !it.always && !it.later).map(it => it.key);
/** Where each place a line links to is, in words (the host's goTo knows the way). */
export const LINK_WORDS = {
  place: ["Mapping", "Mapping → Atlas builder, where devices are placed"],
  walls: ["Mapping", "Mapping → Edit, where walls, doors and windows are drawn"],
  rooms: ["Mapping", "Mapping → Edit, where rooms are drawn and named"],
  receivers: ["Mapping", "Mapping → Edit, where receivers are placed"],
  furnish: ["Mapping", "Mapping → Furnish"],
  la3d: ["Settings", "Settings → Atlas → Live Aboard"],
  weather: ["Settings", "Settings → Atlas → Outdoor weather"],
  showcase: ["Mapping", "Mapping → Atlas builder → Showcase options"],
  atlas: ["Settings", "Settings → Atlas"],
  // Home Assistant's own scene editor (scene_row.js SCENE_PLACE), not a PadSpan page.
  scene_new: ["Home Assistant", "Home Assistant → Settings → Automations & scenes → Scenes"],
  // Audio's matching card (room_controls.js openMatch), opened over the map: no page is left.
  audio_setup: ["Set up", "Audio's setup: which player is in which room"],
};
// The same in the panel's language: linkWords(key) is [the screen, the way there] (LINK_WORDS stays the English one).
const LINK_T = {
  place: () => [t("Mapping"), t("Mapping → Atlas builder, where devices are placed")],
  walls: () => [t("Mapping"), t("Mapping → Edit, where walls, doors and windows are drawn")],
  rooms: () => [t("Mapping"), t("Mapping → Edit, where rooms are drawn and named")],
  receivers: () => [t("Mapping"), t("Mapping → Edit, where receivers are placed")],
  furnish: () => [t("Mapping"), t("Mapping → Furnish")],
  la3d: () => [t("Settings"), t("Settings → Atlas → Live Aboard")],
  weather: () => [t("Settings"), t("Settings → Atlas → Outdoor weather")],
  showcase: () => [t("Mapping"), t("Mapping → Atlas builder → Showcase options")],
  atlas: () => [t("Settings"), t("Settings → Atlas")],
  scene_new: () => ["Home Assistant", t("Home Assistant → Settings → Automations & scenes → Scenes")],
  audio_setup: () => [t("Set up"), t("Audio's setup: which player is in which room")],
};
// i18n context: -
const linkWords = (key) => (LINK_T[key] ? LINK_T[key]() : LINK_WORDS[key]);
/** Where each is, for the host's goTo({view, tab, part}): the panel's own
 *  screen, its tab, and the card on it (settings.js data-focus-part). */
export const GO_TO = {
  place: { view: "maps", tab: "lights" }, showcase: { view: "maps", tab: "lights" },
  walls: { view: "maps", tab: "edit" }, rooms: { view: "maps", tab: "edit" }, receivers: { view: "maps", tab: "edit" },
  furnish: { view: "maps", tab: "furnish" },
  la3d: { view: "settings", tab: "atlas", part: "la3d" }, weather: { view: "settings", tab: "atlas", part: "atlas_weather" },
  atlas: { view: "settings", tab: "atlas" },
  // Where your house is (live_aboard_where.js): the GPS Bridge card on Settings → Tracking.
  gps_bridge: { view: "settings", tab: "presence", part: "gps_bridge" },
};
/** Where a line, a "Set it up" or "Settings → Atlas ›" goes, from either look (one way, review 2026-11-11): a new
 *  scene through the scene row's own way to Home Assistant (scenes.add); Audio's Set up to its matching card over the
 *  map (audio.setup, the host's: an administrator's, a wall's too, since no page is left); else the host's goTo to
 *  GO_TO's place. False where there is no way (the list shows no button for it: canGoTo). */
export function goShow(where, goTo, scenes, audio = null){
  if (!canGoTo(where, goTo, scenes, audio)) return false;
  if (where === "scene_new") { scenes.add("show"); return true; }
  if (where === "audio_setup") { audio.setup(); return true; }
  try { goTo({ ...GO_TO[where], where: String(where) }); return true; } catch (_) { return false; }
}
/** Whether goShow has a way to `where`. */
export function canGoTo(where, goTo, scenes, audio = null){
  if (where === "audio_setup") return !!(audio && typeof audio.setup === "function");
  return where === "scene_new" ? !!(scenes && typeof scenes.add === "function") : typeof goTo === "function" && !!GO_TO[where];
}

// ── the opt-in report's words (telemetry.py HOUSE3D_SHOW_EVENTS holds the same)
// Counts only, never a name, a room or an address: the list opened, each line
// hidden or shown again (by its key), a "not set up" line seen (once per page
// load) and followed, someone sent to where people or tags are switched on,
// and Back to house defaults. And the scene row's (scene_row.js SCENE_EVENTS,
// the same words): the row shown, a scene run or turned off, a new scene or
// an edit opened. And "Tap a light to switch it": a light switched by a tap, or not;
// and the list opened from the flat Map's own ⋯.
export const SHOW_EVENTS = ["house3d_show:opened", "house3d_show:opened:flat", "house3d_show:reset",
  ...SHOW_KEYS.flatMap(k => [`house3d_show:hide:${k}`, `house3d_show:show:${k}`]),
  ...SHOW_KEYS.flatMap(k => [`house3d_show:setup_seen:${k}`, `house3d_show:setup_go:${k}`]),
  "house3d_show:permission:people", "house3d_show:permission:tags",
  ...["row:atlas", "row:aboard", "run:scene", "run:preset", "off:scene", "off:preset", "new:row", "new:show", "new:settings",
      "edit:scene", "edit:yaml", "edit:preset"].map(w => `house3d_show:scene_${w}`),
  // A light switched by a tap in 3D, or one that could not be.
  "house3d_show:light_tap:ok", "house3d_show:light_tap:failed",
  // "Lights as buttons": a tap on one light's button, on a button standing for several, on a room's floor.
  "house3d_show:button_tap:light", "house3d_show:button_tap:several", "house3d_show:button_tap:room",
  // "Rooms as light switches": a room's lights switched on or off by a tap on its floor, or dimmed by a drag.
  "house3d_show:room_tap:on", "house3d_show:room_tap:off", "house3d_show:room_tap:dim",
  // A hold on a person (2026-12-12, views/figure_card.js): their figure's card opened, and a figure saved or removed from it.
  "house3d_show:figure_card:open", "house3d_show:figure_card:saved"];

/** The pref this screen keeps its ticks in. */
export const prefKey = (slotKey) => `show_${slotKey}`;

/** What a screen changed, from its pref: {key: true|false}, known keys only. */
export function readShown(raw){
  let o = null;
  try { o = typeof raw === "string" && raw ? JSON.parse(raw) : null; } catch (_) { o = null; }
  const out = {};
  if (!o || typeof o !== "object" || Array.isArray(o)) return out;
  for (const k of SHOW_KEYS) if (typeof o[k] === "boolean") out[k] = o[k];
  return out;
}

/** One tick changed: the overrides to keep. Back at the house's own default,
 *  the line is forgotten, so it follows the house again. */
export function withTick(over, key, on, house){
  const out = { ...(over || {}) };
  if (!BY_KEY.has(key) || BY_KEY.get(key).always) return out;
  if (on === !!house) delete out[key]; else out[key] = !!on;
  return out;
}

/** A line's own for the house: what the view says (house), else the line's default. */
export function houseOn(house, key){
  const it = BY_KEY.get(key);
  return (house && typeof house[key] === "boolean" ? house[key] : !(it && it.dflt === false)) !== false;
}

/** Every line's state: {key: true|false}; house: {key: the house's own}. */
export function resolveShown(over, house){
  const out = {};
  for (const it of SHOW_ITEMS) out[it.key] = it.always ? true : (over && typeof over[it.key] === "boolean") ? over[it.key] : houseOn(house, it.key);
  return out;
}

/**
 * The lines as drawn: [{group, words, rows: [{key, words, hint, on, always,
 * setup: null | {text, go (a link key) | null, perm ("people" | "tags") | null},
 * link: null | {where, words, title}}]}]. on: the resolved ticks; ready:
 * {key: its setupLine} for each line not set up in this house.
 */
export function rowsOf(on, ready){
  const groups = [];
  for (const [g, gw] of SHOW_GROUPS) {
    const rows = [];
    for (const it of SHOW_ITEMS) {
      if (it.group !== g || it.later || it.homes) continue;
      const r = ready && ready[it.key];
      const link = it.link && LINK_WORDS[it.link] ? { where: it.link, words: linkWords(it.link)[0], title: linkWords(it.link)[1] } : null;
      rows.push({ key: it.key, words: it.words, hint: it.hint, brief: it.brief || null, always: !!it.always, on: !!on[it.key],
                  setup: r && typeof r === "object" ? r : null, link });
    }
    if (rows.length) groups.push({ group: g, words: GROUP_WORDS[g] ? GROUP_WORDS[g]() : gw, rows });
  }
  return groups;
}

/** What a line says when its feature isn't ready in this house: its words,
 *  where "Set it up" goes, and, for people and tags (an administrator's),
 *  the permission path. canGo: the host can open that place (not in Basic,
 *  where the line names it instead); kiosk: a wall, told to set it up from
 *  another screen. */
// i18n context: homes
export function setupLine(key, admin, canGo = true, why = null, kiosk = false){
  const it = BY_KEY.get(key);
  const name = it ? it.words : key;
  if (key === "people" || key === "tags") {
    return { text: key === "people"
               ? (admin ? t("People are off for the whole house. Turn them on?") : t("People are off for the whole house: an administrator turns them on (Views ▾, or View ▾ on a phone → Show people)."))
               : (admin ? t("Beacons and tags are off for the whole house. Turn them on?") : t("Beacons and tags are off for the whole house: an administrator turns them on (Views ▾, or View ▾ on a phone → Show tags & scanners).")),
             go: null, perm: key, button: admin ? t("Show me the switch ›") : null };
  }
  const SAYS = {
    lights: t("No lights are placed yet."), light_taps: t("No lights are placed yet."), light_buttons: t("No lights are placed yet."), strips: t("No LED strips are placed yet."), fans: t("No ceiling fans are placed yet."),
    motion_sensors: t("No motion sensors are placed yet."), motion_rooms: t("No motion sensors are placed yet."), motion_reach: t("No motion sensors are placed yet."),
    readouts: t("No temperature or air sensors are placed yet."), locks: t("No locks are placed yet."),
    doors: t("No doors are drawn yet."), windows: t("No windows are drawn yet."), covers: t("No door follows a garage door or gate yet."),
    railings: t("No deck or stair rails yet."), radios: t("No receivers are placed yet."), furniture: t("No furniture yet."),
    devices: t("No furniture is a device yet."), stairs: t("No stairs yet."),
    scan_furniture: t("No floor plan here came from a phone's room scan with furniture in it (Mapping → Upload → No floor plan? → Scan the floor)."), room_names: t("No rooms are drawn yet."),
    room_outlines: t("No rooms are drawn yet."), room_row: t("No rooms are drawn yet."), rain: t("Rain and snow aren't set up yet: they need a weather source."),
    theme: t("No theme is on yet."), forest: t("The trees come with the West Coast Forest theme."),
    floor_outlines: t("Floor outlines come with the Atlas's look."),
    trails: t("Trails follow people and tags: turn one of them on first."),
    trails_live: t("Trails need live data (Traceback's last half hour)."),
    scenes: t("No lighting scenes yet: a Home Assistant scene with a placed light, or a Whole house preset that lights one floor."),
  };
  const said = typeof why === "string" && why ? why : SAYS[key] || t("{name} isn't set up yet.", { name });
  const go = it && it.link && key !== "trails" ? it.link : null;
  // Where, in words: a PadSpan page is named as one, for a wall's "from another screen".
  const where = go ? (go === "scene_new" ? linkWords(go)[1] : `PadSpan → ${linkWords(go)[1]}`) : "";
  const make = key === "scenes";
  const text = !go ? said
    : kiosk ? said + " " + (make ? t("Make one from another screen, in {where}.", { where }) : t("Set it up from another screen, in {where}.", { where }))
    : !admin ? said + " " + (make ? t("An administrator makes scenes in {where}.", { where: linkWords(go)[1] }) : t("An administrator sets it up in {where}.", { where: linkWords(go)[1] }))
    : canGo ? said + " " + (make ? t("Make one?") : t("Set it up?")) : said + " " + (make ? t("It's done in {where}.", { where: linkWords(go)[1] }) : t("It's set up in {where}.", { where: linkWords(go)[1] }));
  const can = admin && canGo && !kiosk;
  return { text, go: can ? go : null, perm: null, button: can && go ? t("Yes ›") : null };
}
// i18n context: -

/**
 * The flat Map's ⋯ list (lights_map.js, the Atlas tab and its walls): this
 * same list, with only the lines the flat Map honours (FLAT_KEYS that this
 * screen has), on this screen's own pref, so a tick here is the 3D look's
 * too and the reverse. Returns createShowMenu's v (but root, anchor, guard).
 * o = { prefs: {get, set}, slot, lines() → keys shown, ready() → {key:
 * setupLine} not set up, go(where, key), canGo(where), count(name), changed(key):
 * the flat Map follows a tick (null: every line) }. A setupLine with note: true
 * is a ticked line with nothing to show yet, known only once it is asked for
 * (Ripple's radio links): said under the line, whose tick stays its own, so it
 * can be unticked (and stop asking).
 */
export function flatMenu(o){
  const over = () => readShown(o.prefs.get(prefKey(o.slot)));
  const save = (x) => o.prefs.set(prefKey(o.slot), JSON.stringify(x));
  const lines = () => o.lines().filter(k => FLAT_KEYS.includes(k));
  return {
    rows: () => {
      const ready = o.ready(), on = resolveShown(over(), {}), keys = lines();
      for (const [k, r] of Object.entries(ready)) if (!r.note) on[k] = false;
      return rowsOf(on, ready).map(g => ({ ...g, rows: g.rows.filter(r => keys.includes(r.key)).map(r => (r.key === "scenes" ? { ...r, link: null } : r)) }))
        .filter(g => g.rows.length);
    },
    changed: () => lines().some(k => k in over()),
    toggle: (key) => {
      const r = o.ready()[key];
      if (r && !r.note) return;
      const was = resolveShown(over(), {})[key];
      save(withTick(over(), key, !was, houseOn({}, key)));
      o.count(`house3d_show:${was ? "hide" : "show"}:${key}`);
      o.changed(key);
    },
    setup: (row) => { if (row.setup && row.setup.go) { o.count(`house3d_show:setup_go:${row.key}`); o.go(row.setup.go, row.key); } },
    go: (where, key) => o.go(where, key),
    canGo: (where) => !!o.canGo(where),
    reset: () => {
      const keys = lines();
      save(Object.fromEntries(Object.entries(over()).filter(([k]) => !keys.includes(k))));
      o.count("house3d_show:reset");
      o.changed(null);
    },
    opened: () => o.count("house3d_show:opened:flat"),
  };
}

// ── the dropdown ─────────────────────────────────────────────────────────────
const CSS = `
.la3d-more{all:unset;box-sizing:border-box;position:absolute;left:70px;top:14px;z-index:2;width:44px;height:44px;border-radius:50%;
  display:flex;align-items:center;justify-content:center;cursor:pointer;color:#e2e8f0;font:800 22px/1 system-ui,"Segoe UI",sans-serif;
  letter-spacing:1px;background:rgba(6,14,9,.86);border:1px solid rgba(120,190,155,.26);box-shadow:0 4px 14px rgba(0,0,0,.35);
  transition:opacity .25s ease,visibility .25s}
.la3d-more:hover,.la3d-more:focus-visible,.la3d-more[aria-expanded="true"]{background:rgba(45,106,79,.92);border-color:#52b788}
.la3d-more.la3d-changed::after{content:"";position:absolute;right:-3px;top:-3px;width:14px;height:14px;border-radius:50%;background:var(--accent,#52b788);
  border:2px solid rgba(6,14,9,.95);box-shadow:0 0 6px var(--accent,#52b788)}
.la3d.la3d-bare .la3d-more,.la3d.la3d-bare .la3d-show{opacity:0;visibility:hidden;pointer-events:none}
/* On the flat Map: a rail button (styles.css .lv-railbtn, lights_map.js), with the same dot. */
.la3d-flatmore.la3d-changed::after{content:"";position:absolute;right:-4px;top:-4px;width:10px;height:10px;border-radius:50%;background:var(--accent,#52b788);
  border:2px solid rgba(6,14,9,.95)}
/* Vacation Mode's banner (z-index 40) steps under the flat Map's open list, as it does under the 3D look's
   (its data-la3d-menu rule); lights_map.js marks the card while the list is open. */
.lv-mapcard[data-la3d-flatmenu] > .lv-vacation{z-index:4}
/* The flat Map's list (review 2026-11-11: on a phone the card is short, and 100% - 132px left its lines 4 px): from
   the card's top, inside the card whatever its height (the card clips: a 260 px floor cut the footer row off a 247 px
   card, item 11), its lines scrolling between the heading and the footer. The 3D look's list is as it was. */
.lv-mapcard > .la3d-show{top:8px;max-height:calc(100% - 16px)}
.lv-mapcard > .la3d-show .la3d-sbody{flex:1 1 auto;min-height:0}
.la3d-show{position:absolute;left:10px;top:66px;z-index:5;box-sizing:border-box;width:min(640px,calc(100% - 20px));
  max-height:calc(100% - 132px);display:flex;flex-direction:column;border-radius:14px;background:rgba(6,14,9,.96);
  border:1px solid rgba(120,190,155,.3);box-shadow:0 12px 32px rgba(0,0,0,.55);color:#e2e8f0;font:13px/1.35 system-ui,"Segoe UI",Roboto,sans-serif}
.la3d.la3d-narrow .la3d-show{max-height:calc(100% - 120px)}
.la3d-show .la3d-shead{display:flex;align-items:center;gap:8px;padding:10px 8px 6px 14px}
.la3d-show .la3d-shead b{flex:1;font-size:15px}
.la3d-show .la3d-shead span{color:#94a3b8;font-size:12px}
.la3d-show button{all:unset;box-sizing:border-box;cursor:pointer}
.la3d-show .la3d-sx{min-width:40px;height:40px;border-radius:10px;text-align:center;font-size:18px;line-height:40px;color:#94a3b8}
.la3d-show .la3d-sx:hover,.la3d-show .la3d-sx:focus-visible{background:rgba(255,255,255,.08);color:#e2e8f0}
.la3d-show .la3d-sbody{overflow:auto;padding:0 8px 4px;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;columns:2 270px;column-gap:10px}
.la3d-show .la3d-sgrp{break-inside:avoid;padding:4px 0 6px}
.la3d-show .la3d-sgrp > i{display:block;font-style:normal;padding:6px 6px 3px;font-size:11px;font-weight:700;letter-spacing:.06em;
  text-transform:uppercase;color:#7fb79a}
.la3d-show .la3d-srow{display:flex;align-items:flex-start;gap:4px;border-radius:10px}
.la3d-show .la3d-srow:hover{background:rgba(82,183,136,.10)}
.la3d-show .la3d-stick{flex:1;min-width:0;display:flex;align-items:center;gap:10px;min-height:40px;padding:5px 6px;border-radius:10px}
.la3d-show .la3d-stick:focus-visible{outline:2px solid #52b788}
.la3d-show .la3d-sbox{flex:none;width:22px;height:22px;border-radius:6px;border:2px solid #64748b;box-sizing:border-box;display:flex;
  align-items:center;justify-content:center;font:900 14px/1 system-ui,sans-serif;color:#071008}
.la3d-show .la3d-stick[aria-checked="true"] .la3d-sbox{background:#52b788;border-color:#52b788}
.la3d-show .la3d-stick[aria-checked="true"] .la3d-sbox::before{content:"✓"}
.la3d-show .la3d-stick[aria-checked="false"] .la3d-sname{color:#94a3b8}
.la3d-show .la3d-stick[aria-disabled="true"]{cursor:default}
.la3d-show .la3d-stick[aria-disabled="true"] .la3d-sbox{background:#3f5a4b;border-color:#3f5a4b;color:#cbd5e1}
.la3d-show .la3d-stick.la3d-snot .la3d-sbox{background:none;border:2px dashed #475569}
.la3d-show .la3d-stick.la3d-snot .la3d-sname{color:#94a3b8}
.la3d-show .la3d-sname{display:block;font-weight:600;font-size:14px}
.la3d-show .la3d-snote{display:block;font-size:11.5px;color:#94a3b8;margin-top:1px}
.la3d-show .la3d-slink{flex:none;margin:6px 2px 0 0;padding:6px 8px;border-radius:8px;font-size:11.5px;font-weight:700;color:#7dd3fc;white-space:nowrap}
.la3d-show .la3d-slink:hover,.la3d-show .la3d-slink:focus-visible{background:rgba(125,211,252,.12)}
.la3d-show .la3d-setup{margin:-2px 6px 5px 38px;padding:4px 4px 4px 9px;border-radius:9px;background:rgba(251,191,36,.08);border:1px solid rgba(251,191,36,.28);
  font-size:12px;color:#fde68a;display:flex;align-items:center;gap:8px}
.la3d-show .la3d-setup span{flex:1;min-width:0}
.la3d-show .la3d-setup button{flex:none;min-height:30px;padding:5px 11px;border-radius:8px;font-weight:700;color:#071008;background:#fbbf24;white-space:nowrap}
.la3d-show .la3d-setup button:hover,.la3d-show .la3d-setup button:focus-visible{background:#fcd34d}
.la3d-show .la3d-sfoot{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 10px 10px;border-top:1px solid rgba(120,190,155,.18)}
.la3d-show .la3d-sfoot button{padding:8px 12px;border-radius:9px;font-weight:700}
.la3d-show .la3d-sreset{background:rgba(82,183,136,.18);border:1px solid rgba(82,183,136,.45)}
.la3d-show .la3d-sreset[aria-disabled="true"]{opacity:.45;cursor:default}
.la3d-show .la3d-sset{margin-left:auto;color:#7dd3fc}
.la3d-show .la3d-shelp{color:#a7f3d0;border:1px solid rgba(120,190,155,.3)}
/* A feature tip (views/tips.js menuTip) under the heading: quiet, its three answers finger-sized. Never on a wall. */
.la3d-show .la3d-stip{margin:0 10px 6px;padding:8px 10px;border-radius:10px;background:rgba(82,183,136,.08);border:1px solid rgba(82,183,136,.25);
  font-size:12px;line-height:1.4;color:#cbd5e1;display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}
.la3d-show .la3d-stip > span{flex:1 1 240px;min-width:0}
.la3d-show .la3d-stip b{color:#8ee5b4}
.la3d-show .la3d-stip button{min-height:36px;padding:6px 11px;border-radius:8px;font-weight:700;color:#94a3b8}
.la3d-show .la3d-stip button:hover,.la3d-show .la3d-stip button:focus-visible{background:rgba(255,255,255,.08);color:#e2e8f0}
.la3d-show .la3d-stip .la3d-stipgo{color:#071008;background:#52b788}
.la3d-show .la3d-stip .la3d-stipgo:hover,.la3d-show .la3d-stip .la3d-stipgo:focus-visible{background:#74c69d;color:#071008}
.la3d-show .la3d-srow.la3d-spoint{outline:2px solid #52b788;outline-offset:-2px}
:host([data-wall]) .la3d-show .la3d-stip{display:none}
:host([data-wall]) .la3d-more,:host([data-wall]) .la3d-show{zoom:var(--wall-ctl,var(--wall-ui,1))}
/* A wall (2026-11-09, "fits the wall"): the whole list on the screen
   with no scrolling. As wide and tall as the screen lets it be (over the
   bottom bar while it is open), up to five columns (finger-sized rows, 2026-12-24: no longer than four were);
   each line its plain name (no hint under it), a line not
   set up its one short note under it; the rows stay finger-sized. */
:host([data-wall]) .la3d-show{width:min(1240px,calc(100% - 20px));max-height:calc(100% - 76px)}
:host([data-wall]) .la3d-show .la3d-sbody{columns:5 210px}
:host([data-wall]) .la3d-show .la3d-sgrp{break-inside:auto;padding:0 0 4px}
:host([data-wall]) .la3d-show .la3d-sgrp > i{break-after:avoid}
:host([data-wall]) .la3d-show .la3d-srow,:host([data-wall]) .la3d-show .la3d-setup{break-inside:avoid}
:host([data-wall]) .la3d-show .la3d-snote{display:none}
:host([data-wall]) .la3d-show .la3d-snote.la3d-swall{display:block}
:host([data-wall]) .la3d-show .la3d-setup{break-before:avoid;margin:-2px 4px 4px 36px;padding:3px 3px 3px 8px;font-size:11.5px;line-height:1.25}`;

/**
 * One line of the list as drawn, the one way for the ⋯ list (createShowMenu) and the regrouped Atlas's Layers and This
 * screen (views/atlas_homes.js): its tick (its words, where it acts when the host says so, and what it hides or does),
 * its link and its "not set up" note with that note's button. Not set up: greyed, a dashed box; people and tags off for
 * the house: the tick does what the note's button does (the way to their switch, the host's setup). A wall drops the
 * hints (the CSS) but keeps a line's note that it waits on another line (waits: the view's) and the one short line
 * (brief) of a line that changes what a tap does or whose name doesn't say what it does.
 * o = { cls: {row, tick, box, name, note, wall, not, link, setup} (the classes), attr (the row's data attribute),
 *       role (the tick's), wall, toggle(r), setup(r), go(where, key), canGo(where), close(), where(r) (a node after the
 *       name, or null), wrap(fn) (the listener: the view's guard) }
 * Returns [the row, its note or null].
 */
export function showRow(doc, r, o){
  const d = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const stop = (e) => { if (e && e.stopPropagation) e.stopPropagation(); };
  const wrap = o.wrap || ((fn) => fn), c = o.cls;
  const row = d("div", c.row);
  row.setAttribute(o.attr, r.key);
  const tick = d("button", c.tick);
  tick.type = "button";
  tick.setAttribute("role", o.role);
  tick.setAttribute("aria-checked", String(!!r.on));
  const box0 = d("span", c.box);
  const words = d("span", null);
  words.style.minWidth = "0";
  const where = o.where ? o.where(r) : null;
  const name = where ? d("span", c.name) : d("span", c.name, r.words);
  if (where) name.append(doc.createTextNode(r.words), where);
  words.appendChild(name);
  // i18n context: homes
  const note = d("span", c.note, r.always ? t("Always shown") : r.hint);
  if (r.waits) note.classList.add(c.wall);
  else if (r.brief && o.wall) { note.textContent = r.brief; note.classList.add(c.wall); }
  words.appendChild(note);
  tick.append(box0, words);
  // In English the line's name is lower case inside the sentence; other languages keep their capitals.
  const inSentence = currentLanguage() === "en" ? r.words.toLowerCase() : r.words;
  tick.title = r.always ? t("{what}: always shown, so an alarm is never missed", { what: r.words }) : r.on ? t("Hide {what} on this screen", { what: inSentence }) : t("Show {what} on this screen", { what: inSentence });
  // A note (setup.note: ticked, nothing to show yet) is said under a line that stays as it is, to untick.
  const locked = r.setup && !r.setup.perm && !r.setup.note;
  if (r.setup && !r.setup.note) tick.classList.add(c.not);
  if (r.always || locked) { tick.setAttribute("aria-disabled", "true"); if (r.setup) tick.title = r.setup.text; }
  else tick.addEventListener("click", wrap((e) => { stop(e); if (r.setup && r.setup.perm) { o.close(); o.setup(r); } else o.toggle(r); }));
  row.appendChild(tick);
  if (r.link && o.canGo(r.link.where) && !(r.setup && r.setup.button)) {
    const a = d("button", c.link, `${r.link.words} ›`);
    a.type = "button";
    a.title = t("Open {where}", { where: r.link.title });
    // i18n context: -
    a.setAttribute("data-go", r.link.where);
    a.addEventListener("click", wrap((e) => { stop(e); o.close(); o.go(r.link.where, r.key); }));
    row.appendChild(a);
  }
  let s = null;
  if (r.setup) {
    s = d("div", c.setup);
    s.setAttribute("data-setup", r.key);
    s.appendChild(d("span", null, r.setup.text));
    if (r.setup.button && (r.setup.perm || (r.setup.go && o.canGo(r.setup.go)))) {
      const b = d("button", null, r.setup.button);
      b.type = "button";
      b.addEventListener("click", wrap((e) => { stop(e); o.close(); o.setup(r); }));
      s.appendChild(b);
    }
  }
  return [row, s];
}
const SHOW_ROW_CLS = { row: "la3d-srow", tick: "la3d-stick", box: "la3d-sbox", name: "la3d-sname", note: "la3d-snote", wall: "la3d-swall",
  not: "la3d-snot", link: "la3d-slink", setup: "la3d-setup" };

/**
 * The ⋯ button and its list, in the view's element. v = {
 *   root, guard(fn)
 *   rows()           rowsOf(...) for the list now
 *   changed()        has this screen changed anything (the ⋯ wears a dot)?
 *   toggle(key)      tick or untick a line; the view redraws
 *   setup(row)       a "not set up" line's button
 *   go(where)        a link (null: the host has no way there)
 *   canGo(where)     can the host go there (the 3D look: anywhere at all)?
 *   reset()          Back to house defaults
 *   opened()         the list opened (the report)
 *   seen(rows)       the lines shown (the report: "not set up" seen)
 *   onOpen(), onClose()   the view closes its other menus, and repaints
 *   howto()          optional: "How it works" at the list's foot opens the view's card of every gesture
 *   tip(keys)        optional: a feature tip for this list (views/tips.js menuTip: the host
 *                    hands none on a wall), asked once each time it opens; keys: its lines
 * }
 */
export function createShowMenu(v){
  const doc = v.root.ownerDocument || document;
  const d = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const css = d("style");
  css.textContent = CSS;
  v.root.appendChild(css);
  // v.button: a ⋯ the host already drew (the flat Map's, in its rail), the
  // list opening over v.root; else this one, beside the compass.
  const btn = v.button || d("button", "la3d-more", "⋯");
  if (!v.button) {
    btn.type = "button";
    btn.title = t("Show on this screen: pick what the map shows");
    btn.setAttribute("aria-label", t("Show on this screen: pick what the map shows"));
    btn.setAttribute("aria-haspopup", "true");
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("data-la3d-more", "");
    v.root.appendChild(btn);
  }
  let box = null, off = null;
  const stop = (e) => { if (e && e.stopPropagation) e.stopPropagation(); };
  for (const ev of ["pointerup", "wheel", "dblclick"]) btn.addEventListener(ev, stop);
  // A wall (data-wall on the host, ?kiosk=1 or a window filling the screen): never a tip, whatever the host hands in.
  const onWall = () => {
    try {
      const host = v.root.getRootNode && v.root.getRootNode().host;
      return !!((host && host.hasAttribute && host.hasAttribute("data-wall")) || (v.root.closest && v.root.closest("[data-wall]")));
    } catch (_) { return false; }
  };
  /** The feature tip's line (views/tips.js menuTip), or null: Show me points at its line here, or leaves for its place. */
  function tipRow(){
    if (typeof v.tip !== "function" || onWall()) return null;
    let tp = null;
    try { tp = v.tip(v.rows().flatMap(g => g.rows.map(r => r.key))); } catch (_) { tp = null; }
    if (!tp) return null;
    const w = d("div", "la3d-stip");
    w.setAttribute("data-la3d-tip", tp.id);
    w.setAttribute("role", "note");
    const words = d("span", null);
    words.append(d("b", null, tp.title + ". "), d("span", null, tp.body));
    w.appendChild(words);
    const act = (label, cls, word, fn) => {
      const b = d("button", cls, label);
      b.type = "button";
      b.setAttribute("data-la3d-tip-act", word);
      b.addEventListener("click", v.guard((e) => { stop(e); w.remove(); fn(); }));
      w.appendChild(b);
    };
    if (tp.canGo) act(tp.words.go, "la3d-stipgo", "go", () => {
      tp.go();
      if (!tp.line) { close(); return; }
      const row = box && box.querySelector(`[data-show="${tp.line}"]`);
      if (row) { row.classList.add("la3d-spoint"); try { row.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (_) { /* in view */ } }
    });
    act(tp.words.notNow, null, "not_now", () => tp.notNow());
    act(tp.words.off, null, "off", () => tp.off());
    return w;
  }
  btn.addEventListener("click", v.guard((e) => { stop(e); if (box) close(); else open(); }));

  function close(){
    if (off) off();
    off = null;
    if (box && box.parentNode) box.parentNode.removeChild(box);
    const was = !!box;
    box = null;
    btn.setAttribute("aria-expanded", "false");
    if (was && v.onClose) v.onClose();
  }
  function paint(){
    if (!box) return;
    const body = box.querySelector(".la3d-sbody"), top = body ? body.scrollTop : 0;
    while (body.firstChild) body.removeChild(body.firstChild);
    const groups = v.rows();
    for (const g of groups) {
      const gEl = d("div", "la3d-sgrp");
      gEl.setAttribute("role", "group");
      gEl.setAttribute("aria-label", g.words);
      gEl.appendChild(d("i", null, g.words));
      // Each line (showRow); a wall drops the hints (columns, no scrolling) but keeps waits and brief.
      const wall = onWall();
      for (const r of g.rows) {
        const [row, s] = showRow(doc, r, { cls: SHOW_ROW_CLS, attr: "data-show", role: "menuitemcheckbox", wall, wrap: v.guard,
          toggle: (x) => { v.toggle(x.key); paint(); }, setup: (x) => v.setup(x), go: (where, key) => v.go(where, key),
          canGo: (where) => v.canGo(where), close });
        gEl.appendChild(row);
        if (s) gEl.appendChild(s);
      }
      body.appendChild(gEl);
    }
    body.scrollTop = top;
    const reset = box.querySelector(".la3d-sreset");
    if (reset) reset.setAttribute("aria-disabled", String(!v.changed()));
    btn.classList.toggle("la3d-changed", !!v.changed());
    if (v.seen) v.seen(groups);
  }
  function open(){
    close();
    if (v.onOpen) v.onOpen();
    box = d("div", "la3d-show");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-label", t("Show on this screen"));
    box.setAttribute("data-la3d-show", "");
    box.setAttribute("data-show-list", "");          // the shared stylesheet's word for it: the alarm shield gives way
    for (const ev of ["pointerdown", "pointerup", "wheel", "dblclick", "contextmenu"]) box.addEventListener(ev, stop);
    const head = d("div", "la3d-shead");
    head.appendChild(d("b", null, t("Show on this screen")));
    head.appendChild(d("span", null, t("Only this screen changes")));
    const x = d("button", "la3d-sx", "✕");
    x.type = "button"; x.title = t("Close"); x.setAttribute("aria-label", t("Close"));
    x.addEventListener("click", v.guard((e) => { stop(e); close(); }));
    head.appendChild(x);
    const body = d("div", "la3d-sbody");
    body.setAttribute("role", "menu");
    const foot = d("div", "la3d-sfoot");
    const reset = d("button", "la3d-sreset", t("Back to house defaults"));
    reset.type = "button";
    reset.title = t("Show everything as the house's settings say, on this screen");
    reset.addEventListener("click", v.guard((e) => { stop(e); if (!v.changed()) return; v.reset(); paint(); }));
    foot.appendChild(reset);
    // How it works (the view's card of every gesture), from every screen's list, a wall's too.
    if (typeof v.howto === "function") {
      const how = d("button", "la3d-shelp", t("How it works"));
      how.type = "button"; how.title = t("Every tap, hold and drag in Live Aboard, by thing");
      how.setAttribute("data-la3d-howto", "");
      how.addEventListener("click", v.guard((e) => { stop(e); close(); v.howto(); }));
      foot.appendChild(how);
    }
    if (v.canGo("atlas")) {
      const set = d("button", "la3d-sset", t("Settings → Atlas ›"));
      set.type = "button"; set.title = t("Open Settings → Atlas: the house's own settings");
      set.addEventListener("click", v.guard((e) => { stop(e); close(); v.go("atlas", null); }));
      foot.appendChild(set);
    }
    const tip = tipRow();
    box.append(...(tip ? [head, tip, body, foot] : [head, body, foot]));
    v.root.appendChild(box);
    btn.setAttribute("aria-expanded", "true");
    paint();
    if (v.opened) v.opened();
    // Closed by a tap anywhere else, or Escape.
    const away = v.guard((e) => { const path = e.composedPath ? e.composedPath() : []; if (box && !path.includes(box) && !path.includes(btn)) close(); });
    const esc = v.guard((e) => { if (e.key === "Escape") { close(); try { btn.focus(); } catch (_) { /* gone */ } } });
    const win = doc.defaultView || (typeof window !== "undefined" ? window : null);
    if (win && win.addEventListener) {
      win.addEventListener("pointerdown", away, true);
      win.addEventListener("keydown", esc);
      off = () => { win.removeEventListener("pointerdown", away, true); win.removeEventListener("keydown", esc); };
    }
  }
  return {
    button: btn,
    open, close, paint,
    get isOpen(){ return !!box; },
    /** The dot on ⋯ (something hidden or shown on this screen), kept up to date. */
    mark(){ btn.classList.toggle("la3d-changed", !!v.changed()); },
    state(){
      return { open: !!box, changed: btn.classList.contains("la3d-changed"),
               rows: box ? [...box.querySelectorAll(".la3d-srow")].map(r => r.getAttribute("data-show")) : [],
               setup: box ? [...box.querySelectorAll(".la3d-setup")].map(r => [r.getAttribute("data-setup"), r.textContent]) : [] };
    },
    dispose(){ close(); try { btn.remove(); css.remove(); } catch (_) { /* gone with the view */ } },
  };
}
