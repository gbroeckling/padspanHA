// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The robot vacuum's card on the Atlas (the owner, 2026-11-27: "when padspan
// has a working robovac, the lower right side of the map should have a robovac
// control card, with a preset clean list for either start full house clean, or
// quick section of house clean"). In the map's lower right corner, flat and in
// 3D, wall screens included, on a screen whose ⋯ list has "Robot vacuum"
// ticked (per screen, off unless ticked: the owner, 2026-11-30, "Too cluttery to have that full card showing all the
// time"), and only while the backend says the robot can be read (ws_robot_atlas.py robot_vacuum_atlas, "shown").
//
//   the state    the robot's status in words and its battery; while it cleans (or holds a clean paused), how far
//                the clean has got ("Cleaning Kitchen · 42 %"), the same number as the badge on its icon
//   the presets  while it can start: "Full house" first, then every room the
//                robot cleans from here, side by side (the owner, 2026-12-03:
//                "Card lists every room itself"), then each group an
//                administrator set up on the robovac card (robovac_works.js
//                presetsPart). Anyone at the screen starts one. Full house
//                asks first (a stray tap on a wall never sends the robot round
//                the whole house); a group starts on its press. A room is
//                picked, not started: a tap picks it or lets it go, and Go
//                starts the rooms picked, together, in the order picked (the
//                owner, 2026-12-04: "choose multiple rooms and then hit go";
//                "Keep it on Full house only": Go asks nothing).
//   while it cleans  Pause and Dock, which ask nothing (the safe direction)
//   a room location run  its line, and Dock only, which ends the run
//   the Beacon improvement program  while it is on: "Beacon reading", its
//                time left and Skip; a reading the robot did not resume from,
//                with Resume; else Bypass (or Turn back on) after Dock
//                (robovac_beacon_line.js; contracts §21.9.4)
//   the round button  an administrator's: the robot's full card
//                (robovac_card.js, through the host's openCard), the one home
//                of every other choice (its controls and presets, its map, all
//                its own settings, then the program on or off, cleans started
//                outside PadSpan, the readings waiting for an answer, presets
//                set up, the results). The owner, 2026-11-29: the choices
//                belong on the card that comes up from the Atlas, and a press
//                and hold on the robot was the only way to it. The owner,
//                2026-11-30: a round button in the corner, as the emergency
//                button is ("More like the emergency lights button and
//                card"): a dial of the same size and make, below the card, on
//                walls too, there on a screen whose "Robot vacuum" line is
//                unticked and while the robot does not answer (the card is
//                where that is fixed); gone only where the screen's own ⋯ line
//                "Robot vacuum button" is unticked.
//
// It reads and acts only through its host (read, act: the host's WebSocket
// calls), never navigates anywhere (a wall stays where it is), and imports
// nothing but its words (group robot), the beacon line's words and buttons,
// and the vacuum-or-mop chips (robovac_mode.js: the answer's entity, the
// host's hass; set through Home Assistant's select, only on a press).

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...(v || {}) }) }));
// The Beacon improvement program's line and buttons (robovac_beacon_line.js, group robot). Optional.
const BEACON = await import(`./robovac_beacon_line.js${_shared}`)
  .catch(() => import(`./robovac_beacon_line.js${new URL(import.meta.url).search}`)).catch(() => null);
// Several robots in one house (robovac_fleet.js, group robot2; 2026-12-01). Optional: without it, robot 1's card.
const FL = await import(`./robovac_fleet.js${_shared}`)
  .catch(() => import(`./robovac_fleet.js${new URL(import.meta.url).search}`)).catch(() => null);
// The robot's vacuum or mop choice at the top of the card (robovac_mode.js, group robot; 2026-12-08). Optional.
const M = await import(`./robovac_mode.js${_shared}`)
  .catch(() => import(`./robovac_mode.js${new URL(import.meta.url).search}`)).catch(() => null);

// "Beacon fell off on last run" (the owner, 2026-12-11): the round button's ring and the card's line flash red; steady
// red where the device asks for less motion.
const TAG_OFF_CSS = "@keyframes padspanTagOffFab{0%,100%{box-shadow:0 0 0 3px #7f1d1d}50%{box-shadow:0 0 0 8px #ef4444}}"
  + "@keyframes padspanTagOffLine{0%,100%{background:#7f1d1d}50%{background:#c81e1e}}"
  + ".padspan-tag-off-fab{animation:padspanTagOffFab 1.2s ease-in-out infinite;border-color:#ef4444!important}"
  + ".padspan-tag-off-line{animation:padspanTagOffLine 1.2s ease-in-out infinite;color:#fff;border-radius:6px;padding:2px 6px}"
  + "@media (prefers-reduced-motion: reduce){.padspan-tag-off-fab{animation:none;box-shadow:0 0 0 5px #b91c1c}"
  + ".padspan-tag-off-line{animation:none;background:#991b1b}}";

/** Seconds between reads when the answer names none (robot_vacuum_atlas poll_s). */
export const POLL_S = 5;
/** After this many failed reads in a row, the reads slow to SLOW_MS. */
export const FAILS = 3;
export const SLOW_MS = 30000;

// The robot's status (vacuum_run.py robot_state, a driver's mapped status), in words.
const STATUS = {
  docked: () => t("Docked"), idle: () => t("Idle"), cleaning: () => t("Cleaning"),
  returning: () => t("Returning to its dock"), paused: () => t("Paused"), moving: () => t("Moving"),
  manual_control: () => t("Under manual control"), error: () => t("Error"),
};

/** How far the clean has got, from the answer's progress (ws_robot_atlas.py through robot_progress.py: there only
 *  while it cleans or holds a clean paused, with the robot's own number or PadSpan's estimate): {pct (0-99), name (the
 *  preset PadSpan started, or null)}, or null: nothing said. */
export function progressOf(answer){
  const p = answer && answer.progress, st = (answer && answer.state) || {};
  if (!p || typeof p !== "object" || !["cleaning", "paused"].includes(st.status)) return null;
  if (typeof p.pct !== "number" || !Number.isFinite(p.pct)) return null;
  return { pct: Math.max(0, Math.min(99, Math.round(p.pct))), name: typeof p.name === "string" && p.name ? p.name : null,
    // Rooms picked and started together (Go): how many (their names only while two fit, name).
    rooms: Number.isInteger(p.rooms) && p.rooms > 1 ? p.rooms : 0 };
}

/** "Cleaning Kitchen", "Cleaning Kitchen, Laundry", "Cleaning 3 rooms" for a progress (progressOf), or null. */
export function cleaningText(pg){
  if (pg && pg.name) return t("Cleaning {name}", { name: pg.name });
  return pg && pg.rooms > 1 ? t("Cleaning {n} rooms", { n: pg.rooms }) : null;
}

/** What robot_vacuum_clean can refuse (tests/fixtures/robot/atlas_errors.json, exactly), in words for anyone at the
 *  screen: what to do, or who does it. */
export const ATLAS_REFUSED = {
  addon_required: () => t("The Robot vacuum add-on is needed for this."),
  no_robot: () => t("No robovac is set up."),
  busy: () => t("A room location run has the robovac now."),
  no_preset: () => t("That preset is gone: an administrator sets presets up on the robovac's card."),
  robot_busy: () => t("The robovac is busy: pause or dock it first."),
  not_supported: () => t("This robovac can't do that from here."),
  preset_stale: () => t("Some of that preset's rooms are no longer on the robovac's map: an administrator sets it up again on the robovac's card."),
  auth: () => t("The robovac asked for its login: an administrator sets it on the robovac's card."),
  refused: () => t("The robovac refused."),
  unreachable: () => t("The robovac did not answer. Is it on and on the network?"),
  bad_login: () => t("The robovac's login can't be used: an administrator fixes it on the robovac's card."),
  address_refused: () => t("PadSpan won't reach the robovac at that address: an administrator checks it on the robovac's card."),
  ha_refused: () => t("Home Assistant could not pass that on to the robovac."),
  unavailable: () => t("Home Assistant says the robovac is unavailable."),
  // Its "New cleans start as" mode can't be set now (robot_ha.set_start_mode): not started in whatever mode it is in.
  mode_not_set: () => t("Home Assistant can't set the robovac's cleaning mode right now, so this clean was not started. Set the mode in the robovac's own app, or pick Last used under New cleans start as."),
  robot_silent: () => t("The robovac is not answering: it may be off or out of battery."),
  // Zones from PadSpan's rooms (plan §16): the robot's map must still sit where it was lined up with the floor.
  map_changed: () => t("The robovac's map has moved since it was lined up with this floor: an administrator lines it up again before rooms can be cleaned from here."),
  no_map: () => t("The robovac's map isn't lined up with a floor yet: an administrator does that before rooms can be cleaned from here."),
  // The server's own rules for every preset (ws_robot_atlas.py, contracts §24.5-§24.7): the screen's confirm, the
  // robot charging on its dock with 40 % or more (vacuum_run.RUN_MIN_BATTERY), and a group that fits one zone clean.
  not_confirmed: () => t("Starting a clean needs this screen's confirm: press the preset again."),
  not_charging: () => t("A clean starts only with the robovac charging on its dock: check that the dock has power and the robovac sits on it."),
  battery_low_run: () => t("A clean starts only with the robovac at 40 % or more: let it charge on its dock first."),
  too_many_zones: () => t("That preset has more rooms than the robovac cleans at once: an administrator splits it into smaller presets on the robovac's card."),
  no_zones: () => t("A room of that preset is too small to clean from here: an administrator changes the preset on the robovac's card."),
  // A group cleaned through Home Assistant's own room cleaning (ws_robot_atlas.py _clean_areas, 2026-12-01).
  areas_untested: () => t("PadSpan has not cleaned rooms through Home Assistant on a robovac of this kind yet: press the preset again and confirm."),
  area_unknown: () => t("A room of that preset is not one of Home Assistant's areas: an administrator adds it as an area in Home Assistant, or changes the preset on the robovac's card."),
  // Home Assistant ties each of the robot's rooms to one area, so what works is tying them where it can, or leaving the
  // room out (brief 2026-12-05 item 3).
  areas_not_mapped: () => t("A room of that preset has none of the robovac's rooms tied to it in Home Assistant, so the robovac can't clean it: an administrator ties them on the robovac's card or in Home Assistant (open the robovac, then Clean areas), or takes that room out of the preset."),
  areas_no_service: () => t("This Home Assistant has no room cleaning for vacuums yet: update Home Assistant."),
  // An area tied to a room the robot no longer has: Home Assistant would leave it out without a word, so nothing was
  // sent (brief 2026-12-05 item 8).
  areas_stale: () => t("A room of that preset is tied in Home Assistant to a room the robovac no longer has on its map, so Home Assistant would leave it out: an administrator ties its rooms again on the robovac's card or in Home Assistant (open the robovac, then Clean areas)."),
  // A room button whose room the robot no longer has (ws_robot_atlas.py, 2026-12-03): nothing was sent.
  room_gone: () => t("That room is no longer one of the robovac's rooms: the card shows its rooms as they are now."),
};

/** robot_vacuum_clean's preset_id for the rooms picked on a card, sent with their room_ids in the order picked. */
export const PICKED = "rooms";
/** More rooms than one start takes (robot_presets.PRESET_ROOMS_MAX, the server's room_ids limit). */
export const PICKED_MAX = 40;

/** A press on a room: picked (at the end of the order) or let go. A new list; never more than PICKED_MAX. */
export function togglePicked(picked, id){
  const was = Array.isArray(picked) ? picked : [];
  if (was.includes(id)) return was.filter(x => x !== id);
  return was.length >= PICKED_MAX ? was : [...was, id];
}

/** The rooms picked that are still among the answer's room buttons (presets with room: true), in the order picked. */
export function keepPicked(picked, presets){
  const here = new Set((Array.isArray(presets) ? presets : []).filter(p => p && p.room === true).map(p => p.id));
  return (Array.isArray(picked) ? picked : []).filter(id => here.has(id));
}

/** How Go looks, on the robot's card and on the Atlas's (the owner, 2026-12-12: "a go button that makes sense,
 *  different color, size, shape"): the one button that sends the robot off, so nothing like the rooms picked beside
 *  it. A pill, not a chip; amber, not the picked rooms' green; taller and bolder; a play mark before its words (drawn
 *  as its background, so its words stay "Go · 2 rooms"). */
const GO_MARK = "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M3 1.5v13l11-6.5z' fill='%231b1405'/%3E%3C/svg%3E\")";
export const GO_LOOK = "box-sizing:border-box;display:inline-flex;align-items:center;justify-content:center;min-height:52px;min-width:176px;"
  + "padding:10px 28px 10px 52px;border-radius:999px;cursor:pointer;font:800 16px/1.1 Inter,system-ui,sans-serif;letter-spacing:.2px;"
  + "color:#1b1405;border:1px solid #fde68a;box-shadow:0 3px 14px rgba(245,158,11,.38),inset 0 1px 0 rgba(255,255,255,.45);"
  + `background:${GO_MARK} no-repeat 24px 50%/16px 16px,linear-gradient(180deg,#fcd34d,#f59e0b)`;

/** Go's words: "Go · 1 room", "Go · 3 rooms". */
export function goText(n){
  return tn(n, "Go · {n} room", "Go · {n} rooms");
}

/** The rooms picked, in words: "Kitchen, Laundry and Entry"; more than four: "5 rooms". */
export function pickedText(names){
  const w = (Array.isArray(names) ? names : []).map(String);
  if (w.length > 4) return tn(w.length, "{n} room", "{n} rooms");
  return w.length < 2 ? w.join("") : t("{list} and {last}", { list: w.slice(0, -1).join(", "), last: w[w.length - 1] });
}

/** Go's own words for a refusal, by code, where a preset's would send the screen to an administrator (the rest: ATLAS_REFUSED). */
export const PICKED_REFUSED = {
  too_many_zones: () => t("That is more rooms than the robovac cleans at once: pick fewer, then Go."),
  no_zones: () => t("One of the rooms picked is too small to clean from here: leave it out, then Go."),
  preset_stale: () => t("One of the rooms picked is no longer on the robovac's map: pick the rooms again."),
  areas_untested: () => t("PadSpan has not cleaned rooms through Home Assistant on a robovac of this kind yet: press Go again and confirm."),
};

/** A pick left this long without a tap on the rooms is let go (review 2026-12-04: a shared wall never keeps someone
 *  else's rooms picked for the next person). */
export const PICK_IDLE_MS = 5 * 60 * 1000;

/** The pick is let go: no tap on the rooms for PICK_IDLE_MS since at (the last tap), or the robot seen cleaning or on its
 *  way (status), from wherever that clean was started. */
export function pickExpired(at, status, now = Date.now()){
  return status === "cleaning" || status === "moving" || (Number(at) > 0 && now - Number(at) >= PICK_IDLE_MS);
}

/** The one-time OK before the first group of rooms cleaned through Home Assistant on a kind of robot (areas_untested);
 *  picked: the rooms picked on the card (Go), not a preset. */
export function areasQuestion(picked = false) {
  return picked
    ? t("PadSpan has not cleaned rooms through Home Assistant on a robovac of this kind yet. It asks Home Assistant to clean the areas of the rooms picked, and Home Assistant sends the robovac to its own rooms tied to them. Go ahead?")
    : t("PadSpan has not cleaned rooms through Home Assistant on a robovac of this kind yet. It asks Home Assistant to clean the areas of this preset's rooms, and Home Assistant sends the robovac to its own rooms tied to them. Go ahead?");
}

/** Start a preset (robot_vacuum_clean, with the screen's confirm). Refused areas_untested: asks once (ask(question,
 *  yes) → true) and sends it again with the OK (ok_areas). Answered No: null, and nothing more is sent. more: the rooms
 *  picked ({room_ids}, preset_id PICKED). */
export async function startPreset(act, presetId, ask, more) {
  const data = { action: "preset", preset_id: presetId, ...(more || {}), confirm: true };
  try { return await act(data); } catch (e) {
    if (!(e && e.code === "areas_untested")) throw e;
    let ok = false;
    try { ok = await ask(areasQuestion(!!(more && more.room_ids)), t("Go ahead")); } catch (_) { ok = false; }
    if (ok !== true) return null;
    return act({ ...data, ok_areas: true });
  }
}

// The overlay family's look (the 0.38.152 Atlas chrome): glass, the normal border, the popover shadow; touch targets
// at least 44 px. Lifted over the map by z-index 4: below Live Aboard's menus (5), above a wall's scene row (3).
// The card and the round button stack in one corner holder (wrap), the button at the bottom.
const C = {
  wrap: "position:absolute;right:12px;z-index:4;box-sizing:border-box;max-width:calc(100% - 24px);display:flex;"
    + "flex-direction:column;align-items:flex-end;gap:8px;pointer-events:none",
  card: "box-sizing:border-box;width:236px;max-width:100%;"
    + "padding:10px 12px 12px;border-radius:14px;background:rgba(6,14,9,.95);border:1px solid rgba(120,190,155,.26);"
    + "box-shadow:0 12px 32px rgba(0,0,0,.5);color:#e2e8f0;font:13px/1.35 Inter,system-ui,sans-serif;pointer-events:auto",
  title: "font-size:10px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:#94a3b8;margin-bottom:4px",
  state: "font-size:14px;font-weight:700;margin-bottom:8px",
  run: "font-size:12px;color:#a7f3d0;margin-bottom:8px",
  list: "display:flex;flex-direction:column;gap:6px",
  // The rooms (answer.presets' room entries): as many to a line as fit, two on the card's width, a long name wrapped;
  // four lines at most (4 × 44 px and the gaps), the rest scrolled inside the row, so a house of many rooms never
  // takes the card past the top of the map. Scaled with the card on a wall (its zoom). Go comes after the row, never
  // scrolled away inside it.
  rooms: "display:flex;flex-wrap:wrap;gap:6px;max-height:194px;overflow-y:auto;overscroll-behavior:contain",
  // Vacuum, Mop, Vacuum then mop, both at once (robovac_mode.js), above Full house and the rooms: the one the robot is set to filled.
  modes: "display:flex;flex-wrap:wrap;gap:6px;margin:2px 0 10px",
  mode: "box-sizing:border-box;flex:1 1 auto;min-width:0;min-height:44px;padding:8px 10px;border-radius:10px;cursor:pointer;"
    + "text-align:center;font:600 13px/1.2 Inter,system-ui,sans-serif;color:#e2e8f0;background:rgba(255,255,255,.04);"
    + "border:1px solid rgba(120,190,155,.26)",
  modeOn: "box-sizing:border-box;flex:1 1 auto;min-width:0;min-height:44px;padding:8px 10px;border-radius:10px;cursor:pointer;"
    + "text-align:center;font:700 13px/1.2 Inter,system-ui,sans-serif;color:#fff;background:#2d6a4f;border:2px solid #52b788",
  room: "box-sizing:border-box;flex:1 1 96px;min-width:0;min-height:44px;padding:8px 10px;border-radius:10px;cursor:pointer;"
    + "text-align:left;overflow-wrap:anywhere;font:600 13px/1.25 Inter,system-ui,sans-serif;color:#e2e8f0;"
    + "background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.26)",
  // A room picked: filled (the palette's deep green, its accent edge), bold, a ✓ before its name (seen across a room on
  // a wall too). Only a picked room is filled: Full house is an outline (full).
  roomOn: "box-sizing:border-box;flex:1 1 96px;min-width:0;min-height:44px;padding:8px 10px;border-radius:10px;cursor:pointer;"
    + "text-align:left;overflow-wrap:anywhere;font:700 13px/1.25 Inter,system-ui,sans-serif;color:#fff;"
    + "background:#2d6a4f;border:2px solid #52b788",
  // Full house: set apart by an accent outline, never filled, so it never looks picked (review 2026-12-04).
  full: "box-sizing:border-box;width:100%;min-height:44px;padding:8px 12px;border-radius:10px;cursor:pointer;text-align:left;"
    + "font:700 13px/1.25 Inter,system-ui,sans-serif;color:#e2e8f0;background:rgba(255,255,255,.04);border:2px solid #52b788",
  btn: "box-sizing:border-box;width:100%;min-height:44px;padding:8px 12px;border-radius:10px;cursor:pointer;text-align:left;"
    + "font:600 13px/1.25 Inter,system-ui,sans-serif;color:#e2e8f0;background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.26)",
  // The round button: the emergency button's dial (styles.css .lv-emerg-dial), in the robot's green: a 72 px ring of
  // 16 px band, and the 40 px centre with the robot. One button: ring and centre both open the card.
  fab: "appearance:none;margin:0;padding:0;font:inherit;color:inherit;box-sizing:border-box;position:relative;display:block;width:72px;height:72px;flex:none;align-self:flex-end;"
    + "border-radius:50%;cursor:pointer;background:repeating-conic-gradient(rgba(183,228,199,.18) 0 12deg,rgba(8,26,17,.94) 12deg 30deg);"
    + "border:2px solid rgba(183,228,199,.65);box-shadow:0 4px 14px rgba(0,0,0,.5);pointer-events:auto",
  fabMid: "position:absolute;inset:14px;border-radius:50%;display:flex;align-items:center;justify-content:center;color:#fff;"
    + "background:radial-gradient(circle at 40% 35%,#40916c,#2d6a4f 60%,#1b4332);border:2px solid #b7e4c7;"
    + "box-shadow:0 0 0 2px rgba(27,67,50,.7);pointer-events:none",
  primary: "box-sizing:border-box;width:100%;min-height:44px;padding:8px 12px;border-radius:10px;cursor:pointer;text-align:left;"
    + "font:700 13px/1.25 Inter,system-ui,sans-serif;color:#e2e8f0;background:#2d6a4f;border:1px solid #52b788",
  // The robots' tabs, with two robots or more (robovac_fleet.js tabsRow): small, side by side, still finger-sized.
  tabs: "display:flex;gap:6px;flex-wrap:wrap",
  tab: "box-sizing:border-box;min-height:36px;padding:6px 10px;border-radius:9px;cursor:pointer;"
    + "font:600 12px/1.2 Inter,system-ui,sans-serif;color:#e2e8f0;background:rgba(255,255,255,.04);border:1px solid rgba(120,190,155,.26)",
  tabOn: "box-sizing:border-box;min-height:36px;padding:6px 10px;border-radius:9px;cursor:pointer;"
    + "font:700 12px/1.2 Inter,system-ui,sans-serif;color:#e2e8f0;background:#2d6a4f;border:1px solid #52b788",
};

/**
 * The robot's card for one screen. o:
 *   read(robot) resolves to robot_vacuum_atlas's answer for that robot (its id; "1": robot 1, whose request names
 *               none). With two robots or more the answer names them all ("robots": their names and statuses)
 *   act(data)   resolves to robot_vacuum_clean's answer for {action, preset_id, confirm} (and "robot" for a robot
 *               other than robot 1)
 *   count(word) the opt-in report's robot_atlas:<word>
 *   toast(m, bad), and redraw(): the host draws its map again (the card turned shown or hidden)
 *   errorText(e) the host's words for an error outside ATLAS_REFUSED (ui_error.js errorText; it cannot happen while
 *               atlas_errors.json holds); without it, the server's own sentence
 *   openCard(robot)  optional: opens the robot's full card (robovac_card.js) on that robot: with two robots or more
 *               the one cleaning, else the one last used (robovac_fleet.js chooseRobot); undefined while this card
 *               has no answer naming them (the full card then picks). admin() says whether this user may use it.
 *               Without both, no round button for it
 * Returns { node, stop }.
 */
export function createRobotCard(o = {}){
  let answer = null, on = false, timer = null, asking = false, fails = 0, busy = false;
  let btn = false, wall = false, look = "flat", ask = null, foot = 0, pin = false, drawn = "";
  // The robot shown (robot_fleet.py): "1" until an answer names two robots or more, then the one cleaning, else the
  // one last used in this browser, until a tab picks another.
  let robot = "1", chosen = false, again = false;
  // The rooms picked on this screen, by id, in the order picked (2026-12-04): kept across reads and draws, in memory
  // only; gone when the clean starts, the card goes, or another robot is shown; a room no longer offered drops out.
  let picked = [];
  // When the rooms were last tapped (pickExpired), and the rooms' row last drawn with the robot it was drawn for: its
  // scroll is kept when the card is drawn again (a tap low in a long row never jumps back to the top).
  let pickedAt = 0, rows = null, rowsFor = null;
  const several = () => !!(FL && answer && FL.several(answer.robots));
  // For the robot a button was drawn for (review round 3: a tab tap or a fallback during a start's confirm sent
  // Full house to the robot shown then); none named: the robot shown.
  const act = (data, r = robot) => o.act(FL ? FL.withRobot(r, data) : data);
  const say = (fn, ...a) => { try { if (typeof fn === "function") fn(...a); } catch (_) { /* the host's */ } };
  const count = (w) => say(o.count, w);
  const toast = (m, bad) => say(o.toast, m, bad);
  // A refusal in words: the Atlas's own for every code robot_vacuum_clean sends, else the host's.
  const refusal = (e) => {
    const code = e && e.code;
    if (ATLAS_REFUSED[code]) return ATLAS_REFUSED[code]();
    try { if (typeof o.errorText === "function") return o.errorText(e); } catch (_) { /* the server's sentence below */ }
    return String((e && e.message) || code || "");
  };
  const now = (v) => { try { return typeof v === "function" ? v() : v; } catch (_) { return null; } };
  // The robot's vacuum-or-mop setting (robovac_mode.js): its Home Assistant vacuum from the answer, the host's hass.
  const modeNow = () => (M && answer && typeof answer.entity === "string" ? M.modeOf(now(o.hass), answer.entity) : null);
  const el = document.createElement("div");
  el.className = "ps-robot-atlas";
  el.setAttribute("data-robot-atlas", "");
  el.setAttribute("role", "group");
  el.setAttribute("aria-label", t("Robovac"));
  // The map under it neither pans, zooms nor picks a room from a press on the card.
  for (const ev of ["pointerdown", "pointerup", "click", "dblclick", "wheel", "touchstart"]) el.addEventListener(ev, (e) => { if (e && e.stopPropagation) e.stopPropagation(); });
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const shown = () => !!(on && answer && answer.shown === true);
  // The round button to the robot's full card: an administrator's, walls included, wherever the host wants it (button).
  const fabShown = () => btn && typeof o.openCard === "function" && now(o.admin) === true;
  const visible = () => shown() || fabShown();
  const pollMs = () => 1000 * (Number(answer && answer.poll_s) > 0 ? Number(answer.poll_s) : POLL_S);
  const hidden = () => typeof document !== "undefined" && document.hidden === true;

  function halt(){ if (timer) clearTimeout(timer); timer = null; }
  function schedule(ms){ halt(); timer = setTimeout(tick, ms); }
  async function tick(){
    timer = null;
    if (!on) return;
    // The page hidden (a wall's screen off, another tab): the robot is not read for nobody; looked at again later.
    if (!hidden()) await readNow();
    if (on && !timer) schedule(fails >= FAILS ? SLOW_MS : pollMs());
  }
  async function readNow(){
    if (asking) { again = true; return; }    // asked while a read is out (a tab): read once more when it lands
    asking = true; again = false;
    const was = visible(), asked = robot;
    let got = null, ok = true;
    try { got = await o.read(asked); } catch (_) { ok = false; }
    asking = false;
    if (!on) return;                          // unticked or stopped meanwhile: the answer is nobody's
    // Another robot picked while the read was out (review 2026-12-01): this answer is not the one shown; read again.
    if (asked !== robot || again) { again = false; readNow(); return; }
    // A robot that cannot be asked about (removed on another screen: unknown_robot): robot 1, chosen afresh.
    if (!ok && asked !== "1") { robot = "1"; chosen = false; drawn = ""; picked = []; readNow(); return; }
    // A failed read hides the card (it may say what is no longer so).
    answer = ok && got && typeof got === "object" ? got : { shown: false, why: "unreadable" };
    fails = ok ? 0 : fails + 1;
    // Two robots or more: the first answer picks the robot shown (the one cleaning, else the last used), read at once;
    // a robot no longer in the house gives way to robot 1.
    if (several()) {
      const ids = answer.robots.map(r => String(r.id));
      const want = !chosen ? FL.chooseRobot(answer.robots, FL.lastRobot()) : ids.includes(robot) ? robot : "1";
      chosen = true;
      if (want !== robot) { robot = want; drawn = ""; picked = []; asking = false; readNow(); return; }
    }
    settle(was);
  }
  // Drawn again from the newest answer; the host told when the card came or went.
  function settle(was){
    draw();
    if (visible() !== was) say(o.redraw);
  }
  function place(){
    const f = Number(now(foot)) || 0;
    el.style.bottom = `${12 + Math.max(0, f)}px`;
    // The map's foot below the screen (the host's pin): at the panel's bottom right instead, where ⛶ waits.
    const pinned = now(pin) === true;
    el.style.position = pinned ? "fixed" : "absolute";
    el.style.right = pinned ? "var(--lv-pin-r,12px)" : "12px";
    // A wall's controls are scaled up to finger size for the distance, as its scene row is.
    if (wall) el.style.zoom = "var(--wall-ctl,var(--wall-ui,1))"; else el.style.removeProperty("zoom");
  }

  function draw(){
    const card = shown(), fab = fabShown();
    if (!card && !fab) { el.style.display = "none"; drawn = ""; rows = null; return; }
    // A room picked that the robot's answer no longer offers drops out (the answer shown is the robot's own); the pick
    // goes after PICK_IDLE_MS without a tap, or once the robot is seen cleaning (pickExpired).
    if (card && String(answer.robot || "1") === robot) {
      picked = keepPicked(picked, answer.presets);
      if (picked.length && pickExpired(pickedAt, (answer.state || {}).status)) picked = [];
    }
    const md = card ? modeNow() : null;
    const sig = JSON.stringify([card ? answer : null, busy, wall, look, fab, picked, md ? [md.eid, md.st.state] : null,
      tagOff()]);
    // Shown again as the column it is (wrap): an empty display would drop its flex, and the button to the left.
    el.style.display = "flex";
    if (sig === drawn) { place(); return; }
    drawn = sig;
    el.style.cssText = C.wrap;
    el.setAttribute("data-look", look);
    place();
    // Read before the old row leaves the page: a browser answers 0 for an element no longer on it.
    const top = rows && rowsFor === robot ? Number(rows.scrollTop) || 0 : 0;
    while (el.firstChild) el.removeChild(el.firstChild);
    rows = null;
    if (tagOff()) {
      const css = mk("style");
      css.textContent = TAG_OFF_CSS;
      el.appendChild(css);
    }
    if (card) el.appendChild(cardBox());
    if (rows && top) rows.scrollTop = top;
    if (fab) el.appendChild(fabButton());
  }
  // The fell-off alarm standing (robot_beacon.atlas_block "tag_off"): the round button and the card's line flash.
  function tagOff(){ return !!(answer && answer.beacon && answer.beacon.tag_off); }
  // The round button: the robot's full card, as a press and hold on the robot opens it.
  function fabButton(){
    const b = mk("button", C.fab);
    b.type = "button";
    b.setAttribute("data-robot-atlas", "open-card");
    if (tagOff()) {
      b.className = "padspan-tag-off-fab";
      b.setAttribute("data-robot-atlas-alarm", "tag-off");
    }
    const words = tagOff() ? t("Beacon fell off on last run") + " · " + t("Robovac: controls, map and settings")
      : t("Robovac: controls, map and settings");
    b.title = words;
    b.setAttribute("aria-label", words);
    const mid = mk("span", C.fabMid);
    mid.innerHTML = '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.9" '
      + 'stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M6.6 8.2a7 7 0 0 1 10.8 0"/>'
      + '<circle cx="12" cy="13.6" r="2.3"/></svg>';
    b.appendChild(mid);
    // Two robots or more named by the last answer: the one cleaning, else the one last used; else the card picks.
    b.addEventListener("click", (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      say(o.openCard, several() ? FL.chooseRobot(answer.robots, FL.lastRobot()) : undefined);
    });
    return b;
  }
  // The card: the robot's status, the Beacon line and the buttons.
  function cardBox(){
    const box = mk("div", C.card);
    box.appendChild(mk("div", C.title, t("Robovac")));
    // Two robots or more: their names, the one shown picked; a tap shows another (kept as the last used).
    const tabs = several() ? FL.tabsRow(mk, { row: C.tabs, btn: C.tab, primary: C.tabOn }, answer.robots, robot, (id) => {
      // Drawn at once (review round 2): the new tab picked, the last robot's buttons gone until its answer lands.
      robot = id; FL.rememberRobot(id); drawn = ""; picked = []; draw(); readNow();
    }) : null;
    if (tabs) { tabs.style.margin = "0 0 8px"; box.appendChild(tabs); }
    // The answer is still the last robot's (a tab just picked, its read on the way): its name only, no buttons.
    if (several() && String(answer.robot || "1") !== robot) {
      box.appendChild(mk("div", C.state, "…"));
      return box;
    }
    const st = answer.state || {}, can = answer.can || {};
    const bk = BEACON ? BEACON.atlasBeacon(answer.beacon) : null;
    let said = (bk && bk.headline) || (st.status ? (STATUS[st.status] ? STATUS[st.status]() : String(st.status)) : t("Status unknown"));
    // How far the clean has got, as on its icon; the Beacon program's own line says what it is doing instead.
    const pg = bk && bk.headline ? null : progressOf(answer);
    if (pg) said = (st.status === "cleaning" && cleaningText(pg) || said) + ` · ${pg.pct} %`;
    const bat = typeof st.battery === "number" ? " · " + t("battery {n} %", { n: st.battery }) + (st.charging === true ? " " + t("(charging)") : "") : "";
    const line = mk("div", C.state, said + bat);
    line.setAttribute("data-robot-atlas", "state");
    if (bk && bk.tagOff) {
      line.className = "padspan-tag-off-line";
      line.setAttribute("role", "alert");
    }
    box.appendChild(line);
    if (bk && bk.line) box.appendChild(mk("div", C.run, bk.line));
    // It stopped on an error in a clean, and what PadSpan did about it (robot_home.py).
    const tr = BEACON && BEACON.troubleWords ? BEACON.troubleWords(answer.trouble) : "";
    if (tr) { const n = mk("div", C.run, tr); n.setAttribute("data-robot-atlas", "trouble"); n.setAttribute("role", "status"); box.appendChild(n); }
    // Rooms sent through Home Assistant a minute ago and the robot still not cleaning (ws_robot_atlas.py unstarted,
    // brief 2026-12-05 item 8): Home Assistant took the request, but its integration may have dropped rooms.
    if (answer.unstarted === true) {
      const un = mk("div", C.run, t("The robovac hasn't started cleaning those rooms. Home Assistant took the request, but the robovac's integration may have left out rooms that are no longer on its map: check its rooms on the robovac's card or in Home Assistant (open the robovac, then Clean areas)."));
      un.setAttribute("data-robot-atlas", "unstarted");
      box.appendChild(un);
    }
    // Vacuum, Mop or both first (the owner, 2026-12-08: "move basic mop to the top of the card"): the robot's own
    // setting, which every clean goes by; not during a room location run.
    const mode = answer.run ? null : modeNow();
    const mr = mode ? M.modeRow(mk, { caption: C.title, row: C.modes, chip: C.mode, chipOn: C.modeOn }, mode, (kind) => setMode(mode, kind), keepMode) : null;
    if (mr) {
      box.appendChild(mr);
      const note = M.modeNote ? M.modeNote(mode, answer.start_mode, robot) : "";
      if (note) { const n = mk("div", C.run, note); n.setAttribute("data-robot-atlas", "mode-note"); box.appendChild(n); }
    }
    const list = mk("div", C.list);
    list.setAttribute("role", "group");
    list.setAttribute("aria-label", t("Cleaning presets"));
    const button = (text, primary, fn, key, into = list, look = null) => {
      const b = mk("button", look || (primary ? C.primary : C.btn), text);
      b.type = "button";
      b.setAttribute("data-robot-atlas", key);
      b.disabled = busy;
      if (busy) b.style.opacity = "0.5";
      // The robot it was drawn for: a button left on screen after a tab was picked never acts on the other robot.
      const drawnFor = robot;
      b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); if (!busy && drawnFor === robot) fn(drawnFor); });
      into.appendChild(b);
      return b;
    };
    if (answer.run) {
      // A room location run (an administrator's): only Dock, which ends it; the points so far stay.
      box.appendChild(mk("div", C.run, t("A room location run is going")));
      if (can.home) button(t("Dock (ends the run)"), false, (r) => doAct({ action: "home" }, undefined, undefined, r), "home");
    } else {
      for (const b of bk ? bk.first : []) button(b.text, !!b.primary, (r) => doAct(b.act, b.ok, undefined, r), b.key);
      if (can.start) {
        let rooms = null;
        for (const p of Array.isArray(answer.presets) ? answer.presets : []) {
          if (!p || !p.id) continue;
          const full = p.id === "full";
          if (!full && !can.rooms) continue;
          if (p.room === true) {
            // A room: in the rooms' own row, after Full house, then Go once one is picked. A tap picks it or lets it go.
            if (!rooms) {
              rooms = mk("div", C.rooms); rooms.setAttribute("data-robot-atlas", "rooms"); list.appendChild(rooms);
              rows = rooms; rowsFor = robot;
              if (picked.length) button(goText(picked.length), true, (r) => go(r), "go", list, `${GO_LOOK};width:100%;margin-top:4px`);
            }
            const on = picked.includes(p.id);
            const b = button((on ? "✓ " : "") + String(p.name || ""), false, (r) => pick(p.id, r), "preset-" + p.id, rooms, on ? C.roomOn : C.room);
            b.setAttribute("aria-pressed", on ? "true" : "false");
            continue;
          }
          button(full ? t("Full house") : String(p.name || ""), false, (r) => start(p, r), "preset-" + p.id, list, full ? C.full : null);
        }
      }
      if (can.pause) button(t("Pause"), false, (r) => doAct({ action: "pause" }, undefined, undefined, r), "pause");
      if (can.home) button(t("Dock"), false, (r) => doAct({ action: "home" }, undefined, undefined, r), "home");
      for (const b of bk ? bk.last : []) button(b.text, !!b.primary, (r) => doAct(b.act, b.ok, undefined, r), b.key);
    }
    if (list.firstChild) box.appendChild(list);
    return box;
  }

  // The robot set to vacuum, mop or both (its own select, through the page's Home Assistant); drawn again at once and
  // once more when Home Assistant's state has caught up.
  async function setMode(mode, kind){
    if (busy) return;
    // The robovac the chip was drawn for, and what it was doing: a tab may be picked while Home Assistant answers.
    const mine = robot, going = ((answer && answer.state) || {}).status === "cleaning";
    busy = true; draw();
    try {
      await M.pickMode(now(o.hass), mode, kind);
      // The next clean's mode, over "New cleans start as" (robovac_mode.js); while one goes, only that one's.
      if (M.notePick && !going) M.notePick(mine, kind);
    } catch (e) {
      toast(refusal(e), true);
    } finally {
      busy = false; drawn = ""; draw();
      setTimeout(() => { drawn = ""; draw(); }, 1500);
    }
  }
  // The chip it is set to already: nothing to set, but the next clean is meant to do that (over the standing choice).
  function keepMode(kind){
    if (busy || !M.notePick || ((answer && answer.state) || {}).status === "cleaning") return;
    M.notePick(robot, kind); drawn = ""; draw();
  }
  // A clean sent, with the chip pressed for it (robovac_mode.js withPick); the pick is spent once the clean has started.
  const starter = (forRobot) => async (d) => {
    const got = await act(M && M.withPick ? M.withPick(forRobot, d, (answer || {}).start_mode) : d, forRobot);
    if (M && M.pickUsed) M.pickUsed(forRobot);
    return got;
  };
  // The yes-or-no: the host's in-page box (it does not freeze a wall), else the browser's.
  const yes = (q, y) => (typeof ask === "function" ? ask(q, y) : confirm(q));
  // A preset. Full house is asked first (the owner, 2026-12-04: "Keep it on Full house only"); No: nothing is sent. A
  // group starts on its press, which is the screen's confirm: the server starts a preset only with confirm
  // (robot_vacuum_clean, contracts §24.4). The first group through Home Assistant's own room cleaning on a kind of
  // robot asks once more (startPreset).
  async function start(p, forRobot = robot){
    const full = p.id === "full";
    const name = full ? t("Full house") : String(p.name || "");
    if (full) {
      let ok = false;
      try { ok = await yes(t("Start cleaning the whole house?"), t("Start")); } catch (_) { ok = false; }
      if (ok !== true) { count("cancelled"); return; }
    }
    await doAct({ action: "preset", preset_id: p.id, confirm: true }, t("Started: {name}", { name }),
      (data) => startPreset(starter(forRobot), data.preset_id, yes), forRobot);
  }
  // A room picked or let go: only on the robot it was drawn for.
  function pick(id, forRobot = robot){
    if (forRobot !== robot) return;
    picked = togglePicked(picked, id);
    pickedAt = Date.now();
    draw();
  }
  // Go: the rooms picked, started together in the order picked, at once (picking them was the deliberate act); the
  // pick is cleared once the clean has started, kept on a refusal or a No to the one-time OK.
  async function go(forRobot = robot){
    const here = new Map((answer.presets || []).filter(p => p && p.room === true).map(p => [p.id, p]));
    const rooms = picked.map(id => here.get(id)).filter(Boolean);
    if (!rooms.length) return;
    const ids = rooms.map(p => p.id), name = pickedText(rooms.map(p => String(p.name || "")));
    await doAct({ action: "preset", preset_id: PICKED, room_ids: ids, confirm: true }, t("Started: {name}", { name }),
      (data) => startPreset(starter(forRobot), PICKED, yes, { room_ids: data.room_ids }), forRobot,
      () => { if (forRobot === robot) picked = []; });
  }
  async function doAct(data, okText, send, forRobot = robot, started = null){
    if (busy) return;
    busy = true; draw();
    const was = visible();
    try {
      const got = await (send ? send(data) : act(data, forRobot));
      // Kept only while it is the robot shown (a tab may have been picked meanwhile).
      if (got && typeof got === "object" && "shown" in got && forRobot === robot && String(got.robot || "1") === robot) answer = got;
      if (!(send && got === null)) {                          // null from send: its one OK answered No
        if (okText) toast(okText);
        if (started) started();
      }
    } catch (e) {
      const own = data && data.preset_id === PICKED && e && PICKED_REFUSED[e.code];
      toast(own ? own() : refusal(e), true);
      // A room the robot no longer has: its rooms as they are now, read at once (not at the next poll).
      if (e && e.code === "room_gone" && forRobot === robot) { busy = false; drawn = ""; readNow(); return; }
      // The robot shown was removed meanwhile: robot 1's card, read now.
      if (e && e.code === "unknown_robot" && forRobot === robot && robot !== "1") { robot = "1"; chosen = false; drawn = ""; picked = []; busy = false; readNow(); return; }
    }
    busy = false;
    settle(was);
  }

  /**
   * The card for this render, or null. h: {on (this screen's ⋯ tick), button (the round button to the robot's full
   * card wanted here, ticked or not; unsaid: as on), wall, look ("flat" | "3d"), ask (the host's
   * confirm), foot (the px the host keeps clear across the map's bottom now), pin (true while the map's foot is below
   * the screen: the card goes to the panel's bottom right)}; foot and pin may be functions, read each time the card is
   * drawn. The same element every call; reading starts while on and stops when not.
   */
  function node(h = {}){
    const was = on;
    on = !!h.on; btn = h.button === undefined ? on : !!h.button; wall = !!h.wall; look = h.look === "3d" ? "3d" : "flat"; ask = h.ask || null; foot = h.foot || 0; pin = h.pin || false;
    // Unticked: nothing read, and only the round button where it is wanted.
    // (the same button between calls: a refresh never rebuilds it under a finger).
    if (!on) { halt(); answer = null; fails = 0; picked = []; draw(); return visible() ? el : null; }
    // Turned on: read at once (never an answer from before); on already, reading again only if nothing waits.
    if (!was) tick(); else if (!timer && !asking) schedule(pollMs());
    draw();
    return visible() ? el : null;
  }
  /** No more reads until node() is asked with on again (the page left), and nothing shown from before. */
  function stop(){ on = false; btn = false; halt(); answer = null; fails = 0; drawn = ""; picked = []; el.style.display = "none"; }
  return { node, stop };
}
