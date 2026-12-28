// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The robovac card: the robot vacuum's own card, opened by pressing and
// holding the robot on the Atlas, flat (atlas_aboard.js) or in 3D
// (live_aboard_use.js). A tap there still shows its small card.
//
// 2026-11-24, the owner: "Use the robot optionally as a room location
// enhancement tool. Build that into the robovac card. Again press and hold on
// a map to surface [it]"; and "Are we not building the Valetudo's API into
// PadSpan?": everything here goes to the robot's own Valetudo through
// PadSpan's backend (ws_vacuum.py, vacuum_run.py), never through a Home
// Assistant vacuum entity, and the browser never calls the robot itself.
//
//   the robot   what Valetudo says it is doing and its battery, read every
//               POLL_MS only while the card is open; Start, Pause, Dock
//   Wi-Fi while it cleans  the switch "Collect Wi-Fi while it cleans", off by
//               default (2026-11-25, vacuum_moving.py), and what it kept
//   room location (the rest)  what a run needs and what is missing (the
//               robot's address, its map from Valetudo, the tag stuck on it
//               and whether that tag is heard now), Start a run (every room
//               or one), its progress and Stop, the last run and Undo this run;
//               before a run, a robovac that goes to each spot in its camera
//               patrol says that patrol may speak, with Turn it off while its
//               spoken message is on (2026-12-15)
//
// Everything on it reaches the robot or calibration, so it is an
// administrator's, as every vacuum command is (ws_vacuum.py require_admin);
// anyone else sees where the robot is and says so. Mounted on document.body,
// outside the hosts' shadow roots, so styled inline (lights_map.js's sheets).
// Imports nothing but its words, robovac_works.js and its parts (and robovac_atlas.js's refusals in words).
//
// 2026-11-27: a robot PadSpan reaches through Home Assistant instead (the
// status's "driver", robot_ha.py): only the buttons its integration has, which
// robot and what works with it (robovac_works.js), and Room location only when
// it can be sent to a spot. With neither an address nor such a robot saved,
// "How PadSpan reaches the robot" offers both. A status without "driver" draws
// the card exactly as before.
//
// And its cleaning presets (the owner, 2026-11-27), set up here by an
// administrator and started by anyone from the Atlas's robot card
// (robovac_atlas.js): Full house, and named groups of its rooms.
//
// And the robot's own map (its map camera, PadSpan's rooms on the floor it is
// linked onto, or both) and its own settings from its Home Assistant
// integration (the owner, 2026-11-30: "any and all options"): robovac_own.js.
//
// Its full card, in the order of use (the owner, 2026-11-30: "the press and
// hold on the vac icon on the map could open up the complete card, not a
// silly little card with so little on it. More like the emergency lights
// button and card"): what the robot is doing, Start, Pause and Dock, its
// cleaning presets to start (the Atlas card's: Full house asked first), its map, and all
// its own settings, open; then Setup and results, everything else. Centred on
// a desktop and a bottom sheet on a phone, as the emergency card is. On a wall
// the same card, larger, down to its settings: Setup and results lead away
// from the wall or change calibration, so they stay off it.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
// A robot through Home Assistant, its words (group robot) and the Mapping block's picker. Optional: without it the
// card is the one for a robot running Valetudo.
const W = await import(`./robovac_works.js${_shared}`)
  .catch(() => import(`./robovac_works.js${new URL(import.meta.url).search}`)).catch(() => null);
// The Set up step (map the floor, name its rooms from the floor plan, then presets), where the status has one.
const S = await import(`./robovac_setup.js${_shared}`)
  .catch(() => import(`./robovac_setup.js${new URL(import.meta.url).search}`)).catch(() => null);
// The Beacon improvement program (robovac_beacon.js; group robot). Optional: without it the card is as before.
const B = await import(`./robovac_beacon.js${_shared}`)
  .catch(() => import(`./robovac_beacon.js${new URL(import.meta.url).search}`)).catch(() => null);
// What the robot found (robovac_found.js; group robot). Optional: without it the card is as before.
const F = await import(`./robovac_found.js${_shared}`)
  .catch(() => import(`./robovac_found.js${new URL(import.meta.url).search}`)).catch(() => null);
// The Cleanup card (cleanup_card.js; group robot): the same card in Calibration. Optional: without it the card is as before.
const CU = await import(`./cleanup_card.js${_shared}`)
  .catch(() => import(`./cleanup_card.js${new URL(import.meta.url).search}`)).catch(() => null);
// The Atlas's robot card (robovac_atlas.js): its refusals in words, for the presets started here. Optional.
const A = await import(`./robovac_atlas.js${_shared}`)
  .catch(() => import(`./robovac_atlas.js${new URL(import.meta.url).search}`)).catch(() => null);
// The robot's map and its own settings (robovac_own.js; group robot). Optional: without it the card is as before.
const O = await import(`./robovac_own.js${_shared}`)
  .catch(() => import(`./robovac_own.js${new URL(import.meta.url).search}`)).catch(() => null);
// The robot's vacuum or mop choice at the top (robovac_mode.js; group robot, 2026-12-08). Optional: without it, none.
const M = await import(`./robovac_mode.js${_shared}`)
  .catch(() => import(`./robovac_mode.js${new URL(import.meta.url).search}`)).catch(() => null);
// Several robots in one house (robovac_fleet.js; group robot2, 2026-12-01): which robot, its tabs, adding and removing.
// Optional: without it the card is robot 1's, as before.
const FL = await import(`./robovac_fleet.js${_shared}`)
  .catch(() => import(`./robovac_fleet.js${new URL(import.meta.url).search}`)).catch(() => null);

export const POLL_MS = 3000;
// The Atlas card's answer (its presets to start) is read at most this often while the card is open, and again after a
// button's work: the server keeps it only 2 s, so reading it on every POLL_MS read would ask the robot twice as often.
export const ATLAS_EVERY_MS = 10000;
// The sheet's look, shared with its findings card (robovac_findings.js).
export const SHEET = {
  overlay: "position:fixed;inset:0;z-index:10000;background:rgba(3,8,5,.58);backdrop-filter:blur(6px);"
    + "-webkit-backdrop-filter:blur(6px);display:flex;justify-content:center;align-items:flex-end",
  sheet: "width:100%;max-width:520px;max-height:82vh;overflow:auto;padding:14px 16px 18px;box-sizing:border-box;"
    + "background:linear-gradient(180deg,#101f15,#0b1710);border:1px solid rgba(120,190,155,.26);"
    + "border-radius:18px 18px 0 0;color:#e2e8f0;font:13px/1.45 Inter,system-ui,sans-serif;box-shadow:0 -12px 50px rgba(0,0,0,.6)",
  head: "display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:6px",
  title: "font-weight:800;font-size:16px;color:#5eead4",
  muted: "font-size:12px;color:#94a3b8",
  h: "font-weight:700;font-size:14px;margin:14px 0 4px;padding-top:10px;border-top:1px solid rgba(120,190,155,.15)",
  row: "display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:6px 0",
  btn: "font-size:12px;font-weight:600;padding:6px 14px;border-radius:8px;cursor:pointer;min-height:34px;"
    + "background:rgba(255,255,255,.03);border:1px solid rgba(120,190,155,.18);color:rgba(226,240,232,.85)",
  primary: "font-size:12px;font-weight:600;padding:6px 14px;border-radius:8px;cursor:pointer;min-height:34px;"
    + "color:#e2e8f0;background:#2d6a4f;border:1px solid #52b788",
  input: "font-size:12px;padding:5px 8px;border-radius:6px;border:1px solid rgba(120,190,155,.25);background:#0a140e;color:#e2e8f0;min-width:200px",
  warn: "font-size:12px;color:#fbbf24",
  close: "all:unset;cursor:pointer;padding:0 4px;font-size:18px;line-height:1;color:rgba(226,240,232,.7)",
};
const C = SHEET;

// What Valetudo's StatusStateAttribute says, in words.
const STATUS = {
  docked: () => t("Docked"), idle: () => t("Idle"), cleaning: () => t("Cleaning"),
  returning: () => t("Returning to its dock"), paused: () => t("Paused"), moving: () => t("Moving"),
  manual_control: () => t("Under manual control"), error: () => t("Error"),
};
// How a run ended.
const ENDED = {
  finished: () => t("finished"), stopped: () => t("stopped"), failed: () => t("ended by a problem"),
  time_limit: () => t("stopped at the two-hour limit"), interrupted: () => t("ended when PadSpan restarted"),
  robot_home: () => t("ended: the robovac went back to its dock"), low_battery: () => t("ended: the robovac's battery ran low"),
  taken_over: () => t("ended: someone or a Valetudo timer took the robovac over"),
  beacon_off: () => t("ended: the tag seems to have come off the robovac"),
  running: () => t("running"),
};
// A refusal's code (vacuum_run.py RunRefused, RobotError) in words.
const REFUSED = {
  busy: () => t("A run is going: stop it first."),
  no_map: () => t("Import the robovac's map from Valetudo first."),
  no_address: () => t("Give the robovac's address first."),
  no_tag: () => t("Name the tag on the robovac first."),
  // 2026-11-29: what was typed holds no Bluetooth address, so the tag would never be heard (ws_vacuum.tag_address).
  bad_tag: () => t("That is not the tag's Bluetooth address. Enter it as six pairs, such as AA:BB:CC:DD:EE:FF, or paste PadSpan's own name for it (ble:… or ibeacon:…, ending in its address)."),
  not_ready: () => t("PadSpan is still loading. Try again in a moment."),
  not_loaded: () => t("PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look for PadSpan in its log."),
  no_spots: () => t("No room on the robovac's map has a spot clear of its walls."),
  backup_failed: () => t("Calibration could not be backed up, so the run did not start."),
  auth: () => t("The robovac asked for its Valetudo user name and password (HTTP 401). Enter the ones set in Valetudo."),
  unreachable: () => t("The robovac did not answer. Is it on and on the network?"),
  robot_error: () => t("The robovac reported an error."),
  not_found: () => t("That run is no longer in the list."),
  undone: () => t("That run was undone already."),
  undo_no_backup: () => t("The safety backup couldn't be made, so no calibration point was removed."),
  nothing_held: () => t("Nothing from that run waits to be added."),
  no_backup: () => t("Calibration could not be backed up, so nothing was added."),
  low_battery: () => t("The robovac's battery is low: let it charge first."),
  bad_login: () => t("That address or login cannot be used: put the user and password in their own boxes, without a colon in the user name."),
  no_use: () => t("Choose how the robovac's points are used first."),
  // Some firmware wipes the robot's map (2026-11-27): why, and what fixes it. Imported again onto the floor it cleans,
  // its map is lined up with the rooms there and they stay (robovac_link.js).
  map_changed: () => t("The robovac's map has changed since it was imported, so its spots would land in the wrong places. A robovac can lose its map and make a new one. Importing its map again fixes it: Mapping → Layout → Import from a robovac, on the floor it cleans; your rooms stay."),
  no_dock: () => t("The robovac's map shows no dock: let it find its dock, then import its map again."),
};
// The robot calibration slider (vacuum_use.py; the owner, 2026-12-11: "Add a weight slider on card", "heavy, med,
// light"): one control for the room location runs and the Beacon program's pauses, each step's name and one plain
// sentence of what a spot the robot reads at adds. Nothing chosen for the owner: Start waits for a pick.
const LEVELS = [
  ["off", () => t("Off"), () => t("Nothing goes into calibration; the readings are kept for Find mistakes and the Wi-Fi map.")],
  ["light", () => t("Light"), () => t("A new point at a quarter of your points' weight, only where none lies within 1 m and the room has fewer than 3 points or PadSpan placed the robovac more than 1 m off.")],
  ["medium", () => t("Medium"), () => t("A new point at half weight wherever none lies within 1 m, or beside the old ones where PadSpan placed the robovac more than 1 m off. A spot visited again shares its weight between the visits.")],
  ["heavy", () => t("Heavy"), () => t("A new point at full weight wherever the robovac has none within 0.5 m, and Medium's spots. A spot visited again shares its weight between the visits.")],
];
const words = (code, text) => (REFUSED[code] ? REFUSED[code]()
  : W && W.REFUSED_MORE[code] ? W.REFUSED_MORE[code]() : String(text || code || ""));

let _open = null;
// What says the page may have gone from under the card: Home Assistant's route change, and the browser's Back.
const LEFT = ["location-changed", "popstate"];

/** Close the card, if one is open; then the host's api.onClose, if it gave one (the Mapping block's picker reads
 *  which robot is picked again). */
export function closeRobovacCard(){
  if (!_open) return;
  const o = _open;
  _open = null;
  if (o.timer) clearTimeout(o.timer);
  if (typeof window !== "undefined" && window.removeEventListener) {
    window.removeEventListener("keydown", o.esc);
    for (const ev of LEFT) window.removeEventListener(ev, o.left);
  }
  try { o.overlay.remove(); } catch (_) { /* gone with the page */ }
  if (o.release) o.release();
  try { if (typeof o.onClose === "function") o.onClose(); } catch (_) { /* the host's */ }
}

/** The card as it is now: {admin, status, text} (for the tests). */
export function robovacCardState(){
  return _open ? { admin: _open.admin, status: _open.st.status, text: _open.sheet.textContent } : null;
}

/**
 * Open the robot's card.
 * api   the host's use api: {hass (callWS, user), toast(text, bad), kiosk (a wall), ask(question, yes) (the Atlas's own
 *       yes-or-no box; without it the browser's confirm), cards (the Atlas's views/dialog_keys.js: the card goes up and
 *       closes as every card the Atlas opens; without it, on the body with its own Escape), from (where it opens)}
 * info  optional: {lines} the small card's lines (where its map says it is, when seen); {robot} the robot (its id;
 *       none: robot 1, a house with one robot sends what it always did); {pick: true} from the Atlas's round button
 *       without its card's answer: the robot last used in this browser, then, with two robots or more, the one that
 *       is cleaning (robovac_fleet.js chooseRobot)
 */
export function openRobovacCard(api, info){
  closeRobovacCard();
  const hass = api && api.hass;
  // Which robot (robot_fleet.py): everything on the card is this robot's; robot 1 names none in its requests.
  const robot = String((info && info.robot) || (info && info.pick && FL ? FL.lastRobot() : "1"));
  const admin = !!(hass && hass.user && hass.user.is_admin);
  // A wall (?kiosk=1): the robot's controls, presets, map and settings, larger (the owner, 2026-11-30); nothing that
  // leads away from the wall or changes its setup or calibration (Setup and results stay off it).
  const wall = !!(api && api.kiosk);
  const toast = (m, bad) => { try { if (api && api.toast) api.toast(m, bad); } catch (_) { /* the host's */ } };
  const call = (type, data) => hass.callWS({ type: `padspan_ha/${type}`, ...(data || {}), ...(robot !== "1" ? { robot } : {}) });
  // A request about the house's robots, naming none (robot_fleet, robot_fleet_add, robot_fleet_remove).
  const raw = (type, data) => hass.callWS({ type: `padspan_ha/${type}`, ...(data || {}) });
  // The card again, on another robot (a tab, a robot added or removed): kept as the last used in this browser.
  const reopen = (id) => { if (FL) FL.rememberRobot(id); closeRobovacCard(); openRobovacCard(api, { robot: String(id) }); };
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const overlay = mk("div", C.overlay), sheet = mk("div", C.sheet);
  // As the emergency card (lights_panel.js _openEmergencyCard): a centred card on a desktop, a bottom sheet on a phone.
  const desktop = typeof window !== "undefined" && window.innerWidth > 768;
  if (desktop) { overlay.style.alignItems = "center"; sheet.style.borderRadius = "16px"; sheet.style.maxWidth = "560px"; sheet.style.maxHeight = "88vh"; }
  // The Atlas's cards (api.cards: views/dialog_keys.js, handed by the host, never imported here: a 3D view's heal reaches
  // this file, and the keys must be one copy): on a wall, at the wall's own scale as every card it opens.
  const K = api && api.cards && typeof api.cards.showCard === "function" ? api.cards : null;
  sheet.className = "ps-robovac-card";
  sheet.setAttribute("role", "dialog");
  sheet.setAttribute("aria-label", t("Robovac"));
  overlay.appendChild(sheet);
  if (!K) overlay.addEventListener("click", (e) => { if (e.target === overlay) closeRobovacCard(); });
  for (const ev of ["pointerdown", "pointerup", "wheel"]) sheet.addEventListener(ev, (e) => e.stopPropagation());
  // draft: what was typed in the card's boxes, kept while the card is drawn again on each read.
  // robots: Home Assistant's vacuums (read with the rooms while nothing is set up); who: the robot the rooms are of.
  // segments, zoneRooms: the robot's own rooms and your rooms on its floor (for its presets), from the last answer that
  // had them: only the reads with the rooms carry them. areaMap: likewise, the ties of its rooms to Home Assistant's
  // areas PadSpan proposes (a robot cleaning Home Assistant's areas; robovac_works.js presetsPart).
  // floorMap: the floor its map is linked onto, with its rooms (the status's floor_map, on the reads with the rooms).
  // atlas: the Atlas card's answer (robot_vacuum_atlas): which presets can be started now; atlasAt: when it was asked.
  // roomPick: the rooms picked to start together with Go, by id, in the order picked (2026-12-04): this card's only,
  // gone when it closes or shows another robot (reopen), once the clean has started, after A.PICK_IDLE_MS without a
  // tap, or once the robot is seen cleaning (A.pickExpired); roomPickAt: the last tap. starting: a start on its way,
  // every start button greyed until it is answered (a draw meanwhile never brings back a live Go or group).
  const st = { status: null, err: null, rooms: null, mapCheck: null, room: "", edit: false, draft: {}, robots: null, who: null,
    segments: null, zoneRooms: null, areaMap: null, floorMap: null, atlas: null, atlasAt: 0, roomPick: [], roomPickAt: 0, starting: false };
  const o = { overlay, sheet, admin, st, timer: null, onClose: api && api.onClose, release: null,
    esc: (e) => { if (!K && e.key === "Escape") closeRobovacCard(); },
    mark: `${Date.now()}-${Math.random()}`,
    left: () => { if (!(history.state && history.state.padspanRobovac === o.mark)) closeRobovacCard(); } };
  _open = o;
  if (typeof window !== "undefined" && window.addEventListener) {
    window.addEventListener("keydown", o.esc);
    // The card lies over the page: it goes when a link is followed, even one to this same address (the Atlas, from a leak
    // alarm's notice). The mark stays with the browser's history entry; following a link makes a new one without it, and
    // one Back leads to may have an earlier opening's.
    try { history.replaceState({ ...(history.state || {}), padspanRobovac: o.mark }, ""); } catch (_) { /* any route change closes it */ }
    for (const ev of LEFT) window.addEventListener(ev, o.left);
  }

  const button = (text, act, primary, disabled) => {
    const b = mk("button", primary ? C.primary : C.btn, text);
    b.type = "button";
    b.disabled = !!disabled;
    if (disabled) b.style.opacity = "0.45";
    b.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (b.disabled) return;
      b.disabled = true;
      try { await act(); } finally { b.disabled = false; }
    });
    return b;
  };
  const input = (key, value, placeholder, type) => {
    const i = mk("input", C.input);
    i.type = type || "text"; i.value = st.draft[key] ?? (value || ""); i.placeholder = placeholder || "";
    i.addEventListener("keydown", (e) => e.stopPropagation());
    i.addEventListener("input", () => { st.draft[key] = i.value; });
    return i;
  };
  // A robot through Home Assistant has its own words for a few codes (robovac_works.js HA_REFUSED).
  const say = (code, text) => (W && st.status && st.status.driver && W.HA_REFUSED[code] ? W.HA_REFUSED[code]() : words(code, text));
  const sayErr = (e) => say(e && e.code, e && (e.message || e));
  // Typing in one of its boxes: the read every POLL_MS does not draw the card again under the cursor.
  const typing = () => {
    const a = typeof document !== "undefined" ? document.activeElement : null;
    return !!(a && a !== sheet && typeof sheet.contains === "function" && sheet.contains(a) && (a.localName === "input" || a.localName === "select"));
  };

  async function refresh(rooms){
    if (!admin || _open !== o) return;
    // The panel left (the card's page gone), or the page hidden: no reading the robot for nobody.
    if (overlay.isConnected === false) { closeRobovacCard(); return; }
    if (typeof document !== "undefined" && document.hidden) { o.timer = setTimeout(() => refresh(rooms), POLL_MS); return; }
    readAtlas();
    // A robot running Valetudo at its address brings its map's drawing with the rooms' read (map_data); while its
    // Robot or Both shows, it is asked for again once each MAP_EVERY_MS, as a camera's map data is (robovac_own.js).
    const view = (() => { try { return O ? localStorage.getItem(O.VIEW_KEY) || "" : ""; } catch (_) { return ""; } })();
    const mapDue = !rooms && !!st.mapData && view !== "house" && O && Date.now() - (st.mapAt || 0) >= O.MAP_EVERY_MS;
    try {
      const s = await call("vacuum_robot_status", rooms ? { rooms: true } : mapDue ? { map: true } : {});
      if (_open !== o) return;
      // Another robot picked through Home Assistant (or Change): its rooms are read afresh.
      const who = s && s.driver ? s.driver.entity_id : "";
      if (who !== st.who) { st.who = who; st.rooms = null; st.mapCheck = null; st.segments = null; st.zoneRooms = null; st.areaMap = null; st.floorMap = null; st.mapData = null; }
      if (rooms) st.floorMap = (s && s.floor_map) || null;
      if (s && s.rooms) { st.rooms = s.rooms; st.mapCheck = s.map_check || null; }
      if (s && s.segments) st.segments = s.segments;
      if (s && s.zone_rooms) st.zoneRooms = s.zone_rooms;
      if (s && s.area_map) st.areaMap = s.area_map;
      if (s && s.robots) st.robots = s.robots;
      // Kept between the polls that don't carry it (review 2026-12-01: it went at the next poll).
      if ((rooms || mapDue) && s && "map_data" in s) { st.mapData = s.map_data || null; st.mapAt = Date.now(); }
      st.status = s; st.err = null;
    } catch (e) {
      if (_open !== o) return;
      // A robot removed meanwhile (another screen): the card goes to robot 1.
      if (e && e.code === "unknown_robot" && robot !== "1") { reopen("1"); return; }
      st.err = sayErr(e);
    }
    // With two robots or more (its "fleet"): kept as the last used; opened from the round button without the Atlas
    // card's answer, on the robot that is cleaning instead, once.
    if (FL && st.status && FL.several(st.status.fleet)) {
      if (info && info.pick && !st.picked) {
        st.picked = true;
        const want = FL.chooseRobot(st.status.fleet, robot);
        if (want !== robot) { reopen(want); return; }
      }
      FL.rememberRobot(robot);
    }
    if (!typing()) render();
    // Nothing set up yet: Home Assistant's robots come with the rooms' read, so it stays that read.
    const unset = !!(st.status && !st.status.driver && !(st.status.robot && st.status.robot.url));
    if (_open === o) { if (o.timer) clearTimeout(o.timer); o.timer = setTimeout(() => refresh(!st.rooms || unset), POLL_MS); }
  }
  // The Atlas card's own answer (robot_vacuum_atlas): the presets to start, as it offers them. Beside the status read,
  // at most every ATLAS_EVERY_MS (st.atlasAt 0: now); drawn again when it lands. A failed read: no presets shown.
  function readAtlas(){
    const at = Date.now();
    if (st.atlasAt && at - st.atlasAt < ATLAS_EVERY_MS) return;
    st.atlasAt = at;
    Promise.resolve().then(() => call("robot_vacuum_atlas")).catch(() => null).then((a) => {
      if (_open !== o) return;
      const got = a && typeof a === "object" && a.shown === true ? a : null;
      if (JSON.stringify(got) === JSON.stringify(st.atlas)) return;
      st.atlas = got;
      if (st.status && !typing()) render();
    });
  }
  // A button's work, then the card read again (the presets' answer with it: the robot may have started or stopped).
  const doing = (fn, ok) => async () => {
    try { const r = await fn(); const m = typeof ok === "function" ? ok(r) : ok; if (m) toast(m); }
    catch (e) { toast(sayErr(e), true); }
    st.atlasAt = 0;
    await refresh(false);
  };
  // What robovac_works.js draws with: the card's own pieces, and how a link away closes it.
  const kit = { mk, button, doing, call, C, api, toast, close: closeRobovacCard, ask: (q, yes) => ask(q, yes), raw, robot,
    redraw: () => render() };

  // A yes or no in the host's own box (a wall never freezes on the browser's), else the browser's confirm.
  const ask = async (q, yes) => {
    try { return api && typeof api.ask === "function" ? await api.ask(q, yes) : confirm(q); } catch (_) { return false; }
  };
  // Its cleaning presets to start, as the Atlas's robot card offers them (robot_vacuum_atlas): Full house, then each
  // room the robot cleans from here, then each set up under Cleaning presets below. Full house asks first, in the
  // host's own box (a wall never freezes on the browser's); a group starts on its press (the owner, 2026-12-04: "Keep
  // it on Full house only"); a room is picked or let go, and Go starts the rooms picked together, in the order picked,
  // as the Atlas's card does. Each by the same server rules (robot_vacuum_clean, with its confirm). Greyed while the
  // robot cannot start one; none where the robot can start nothing from here.
  function presetsToStart(){
    const a = st.atlas, can = (a && a.can) || {};
    const list = (a && Array.isArray(a.presets) ? a.presets : []).filter(p => p && p.id);
    if (!list.length) return null;
    // A room picked that the robot no longer offers drops out; the pick goes when idle or the robot cleans.
    st.roomPick = A && A.keepPicked ? A.keepPicked(st.roomPick, list) : [];
    if (st.roomPick.length && A.pickExpired && A.pickExpired(st.roomPickAt, ((a && a.state) || {}).status)) st.roomPick = [];
    const box = mk("div");
    box.setAttribute("data-robovac", "start-presets");
    box.appendChild(mk("div", C.h, t("Clean")));
    // Full house, the rooms, Go, then the groups, in that order (the Atlas's card's).
    const row = mk("div", C.row), groups = mk("div", C.row);
    let rooms = null;
    // A start: the answer kept, its toast, the card read again. ok(): the pick cleared, once it has started.
    const send = async (data, name, more, ok) => {
      if (st.starting) return;
      st.starting = true;
      render();
      try {
        // The first group through Home Assistant's own room cleaning on a kind of robot asks once more (startPreset).
        const start = ((st.status || {}).driver || {}).start_mode;
        const go = async (d) => {
          const was = await call("robot_vacuum_clean", M && M.withPick ? M.withPick(robot, d, start) : d);
          if (M && M.pickUsed) M.pickUsed(robot);
          return was;
        };
        const got = A && A.startPreset ? await A.startPreset(go, data.preset_id, ask, more)
          : await go({ ...data, ...(more || {}) });
        if (got !== null) {                                   // null: its one OK answered No
          if (got && typeof got === "object" && got.shown === true) { st.atlas = got; st.atlasAt = Date.now(); } else st.atlasAt = 0;
          if (ok) ok();
          toast(t("Started: {name}", { name }));
        }
      } catch (e) {
        st.atlasAt = 0;
        const own = more && A && A.PICKED_REFUSED && A.PICKED_REFUSED[e && e.code];
        toast(own ? own() : A && A.ATLAS_REFUSED[e && e.code] ? A.ATLAS_REFUSED[e.code]() : sayErr(e), true);
      } finally {
        st.starting = false;
      }
      await refresh(false);
    };
    for (const p of list) {
      const full = p.id === "full", name = full ? t("Full house") : String(p.name || "");
      const off = !can.start || (!full && !can.rooms) || st.starting;
      if (p.room === true && A && A.togglePicked) {
        // A room: its own row after Full house; a tap picks it (filled, ✓) or lets it go.
        if (!rooms) { rooms = mk("div", C.row); rooms.setAttribute("data-robovac", "start-rooms"); }
        const on = st.roomPick.includes(p.id);
        const b = button((on ? "✓ " : "") + name, async () => {
          st.roomPick = A.togglePicked(st.roomPick, p.id); st.roomPickAt = Date.now(); render();
        }, on, off);
        b.setAttribute("data-preset-start", String(p.id));
        b.setAttribute("aria-pressed", on ? "true" : "false");
        rooms.appendChild(b);
        continue;
      }
      const b = button(name, async () => {
        if (full && (await ask(t("Start cleaning the whole house?"), t("Start"))) !== true) return;
        await send({ action: "preset", preset_id: p.id, confirm: true }, name);
      }, false, off);
      // Full house: an accent outline, never filled, so only a picked room looks picked (review 2026-12-04).
      if (full) { b.style.setProperty("border", "2px solid #52b788"); b.style.setProperty("color", "#e2e8f0"); }
      b.setAttribute("data-preset-start", String(p.id));
      (full ? row : groups).appendChild(b);
    }
    if (row.firstChild) box.appendChild(row);
    if (rooms) {
      box.appendChild(rooms);
      // Go, after the rooms, once one is picked: at once, no question (picking them was the deliberate act).
      if (st.roomPick.length) {
        const go = mk("div", C.row);
        const ids = st.roomPick.slice();
        const names = ids.map(id => String((list.find(p => p.id === id) || {}).name || ""));
        const b = button(A.goText(ids.length), async () => {
          await send({ action: "preset", preset_id: A.PICKED, confirm: true }, A.pickedText(names), { room_ids: ids },
            () => { st.roomPick = []; });
        }, true, !can.start || !can.rooms || st.starting);
        // Its own look (robovac_atlas.js GO_LOOK): a tall amber pill with a play mark, nothing like a picked room.
        if (A.GO_LOOK) b.style.cssText = A.GO_LOOK + (b.disabled ? ";opacity:.45;cursor:default" : "");
        b.setAttribute("data-preset-start", "go");
        go.appendChild(b);
        box.appendChild(go);
      }
    }
    if (groups.firstChild) box.appendChild(groups);
    return box;
  }

  function render(){
    if (_open !== o) return;
    while (sheet.firstChild) sheet.removeChild(sheet.firstChild);
    const head = mk("div", C.head), name = mk("div", C.title, t("Robovac"));
    let x;
    if (K) x = K.closeButton(closeRobovacCard);
    else {
      x = mk("button", C.close, "✕");
      x.type = "button"; x.title = t("Close");
      x.addEventListener("click", (e) => { e.stopPropagation(); closeRobovacCard(); });
    }
    head.append(name, x);
    sheet.appendChild(head);
    // Two robots or more: their tabs; everything below is the picked robot's (robovac_fleet.js).
    const tabs = FL && st.status ? FL.tabsRow(mk, C, st.status.fleet, robot, reopen) : null;
    if (tabs) sheet.appendChild(tabs);
    // The small card's lines (where its map says it is, when seen); not its "hold it" hint: this is that card.
    for (const l of (info && Array.isArray(info.lines) ? info.lines : [])) if (l !== t("Hold it for its card")) sheet.appendChild(mk("div", C.muted, l));
    if (!admin) {
      sheet.appendChild(mk("div", `${C.muted};margin-top:8px`, t("Only an administrator can reach the robovac from here.")));
      return;
    }
    const s = st.status;
    if (!s) { sheet.appendChild(mk("div", `${C.muted};margin-top:8px`, st.err || t("Reading the robovac…"))); return; }
    const running = !!s.run;
    // A robot through Home Assistant (robot_ha.py): its driver block; none for a robot running Valetudo.
    const drv = s.driver || null;

    // ── the robot ──
    const rs = s.state;
    if (rs && rs.error) {
      sheet.appendChild(mk("div", `${C.warn};margin-top:8px`, say(rs.error, rs.text)));
    } else if (rs) {
      // A beacon reading going: its words before Paused (plan §17 "Beacon reading"), its time left and Skip.
      const bh = B && !s.derived ? B.headline(s.beacon) : null;
      const said = bh || (rs.status ? (STATUS[rs.status] ? STATUS[rs.status]() : rs.status) : t("Status unknown"));
      const bat = typeof rs.battery === "number" ? " · " + t("battery {n} %", { n: rs.battery }) + (rs.charging ? " " + t("(charging)") : "") : "";
      sheet.appendChild(mk("div", "font-size:14px;font-weight:700;margin-top:8px", said + bat));
      if (B && s.beacon && !s.derived) { const bl = B.statusLine(kit, s.beacon, { wall }); if (bl) sheet.appendChild(bl); }
      // It stopped on an error in a clean, and what PadSpan did about it (robot_home.py; the owner, 2026-12-15).
      const trouble = B ? B.troubleWords(s.robot && s.robot.trouble) : "";
      if (trouble) { const n = mk("div", C.warn, trouble); n.setAttribute("data-robovac", "trouble"); n.setAttribute("role", "status"); sheet.appendChild(n); }
      const nothing = !wall && B && !s.derived ? B.pointsAlert(s.beacon) : "";
      if (nothing) { const n = mk("div", C.warn, nothing); n.setAttribute("data-robovac", "points-alert"); sheet.appendChild(n); }
      // A wall has no Room location below: a run going is said here.
      if (wall && running) sheet.appendChild(mk("div", C.muted, t("Running in {room}: spot {n} of {total}, {added} added, {skipped} skipped",
        { room: s.run.at_room || "…", n: s.run.spot, total: s.run.spots, added: s.run.added, skipped: s.run.skipped })));
      // Through Home Assistant, only the buttons its integration has (driver.buttons, from its supported features).
      const row = mk("div", C.row), has = (k) => !(drv && drv.buttons && drv.buttons[k] === false);
      // Start on a wall asks first, as the presets do (a stray tap there never sends the robot off); Pause and Dock,
      // the safe direction, ask nothing.
      const startNow = doing(async () => {
        const data = { action: "start" };
        const got = await call("vacuum_robot_control", M && M.withPick ? M.withPick(robot, data, (drv || {}).start_mode) : data);
        if (M && M.pickUsed) M.pickUsed(robot);
        return got;
      });
      if (has("start")) row.append(button(t("Start"), async () => {
        if (wall && (await ask(t("Start the robovac?"), t("Start"))) !== true) return;
        await startNow();
      }, false, running));
      if (has("pause")) row.append(button(t("Pause"), doing(() => call("vacuum_robot_control", { action: "pause" })), false, running));
      if (has("home")) row.append(button(t("Dock"), doing(() => call("vacuum_robot_control", { action: "home" })), false, running));
      sheet.appendChild(row);
    }
    // Vacuum, Mop or both, at the top by Clean and Go (the owner, 2026-12-08: "move basic mop to the top of the card"):
    // the robot's own setting, which every clean goes by, whoever starts it.
    if (M && O) {
      const h = O.liveHass(api), mode = M.modeOf(h, O.vacuumOf(s));
      const mr = M.modeRow(mk, { box: "margin-top:10px", caption: C.muted, row: C.row, chip: `${C.btn};min-height:40px;font-size:13px`,
        chipOn: `${C.primary};min-height:40px;font-size:13px;font-weight:700` }, mode, (kind) => doing(async () => {
        await M.pickMode(h, mode, kind);
        // The next clean's mode, over "New cleans start as"; while one goes, only that one's.
        if (M.notePick && (rs || {}).status !== "cleaning") M.notePick(robot, kind);
      })(), (kind) => {
        // The one it is set to already: nothing to set, but the next clean is meant to do that.
        if (M.notePick && (rs || {}).status !== "cleaning") { M.notePick(robot, kind); render(); }
      });
      if (mr) {
        sheet.appendChild(mr);
        const note = M.modeNote ? M.modeNote(mode, (drv || {}).start_mode, robot) : "";
        if (note) { const n = mk("div", C.muted, note); n.setAttribute("data-robovac", "mode-note"); sheet.appendChild(n); }
      }
    }
    // Its cleaning presets to start, then its map and all its own settings (robovac_own.js), open: walls too.
    const pr = presetsToStart();
    if (pr) sheet.appendChild(pr);
    // "New cleans start as" (robovac_mode.js; the owner, 2026-12-14): under what starts a clean, apart from the chips at
    // the top, which set the robovac now. One joined row, so it doesn't read as those chips. On a wall too: there a
    // start goes by it as well.
    if (M && M.startRow) {
      const seg = "flex:1 1 auto;min-height:40px;padding:6px;outline-offset:-3px;font-size:12px;font-weight:600;cursor:pointer;border:0;"
        + "border-left:1px solid rgba(120,190,155,.3);";
      const sr = M.startRow(mk, { box: "margin-top:14px", caption: "font-size:13px;font-weight:700", line: C.muted,
        row: "display:flex;margin:6px 0;border:1px solid rgba(120,190,155,.3);border-radius:8px;overflow:hidden",
        seg: `${seg}background:rgba(255,255,255,.03);color:rgba(226,240,232,.85)`, segOn: `${seg}background:#2d6a4f;color:#e2e8f0` },
      drv, (mode) => doing(async () => {
        const got = await call("vacuum_robot_start_mode_set", { mode });
        if (M.pickUsed) M.pickUsed(robot);                  // the newer choice wins over a chip pressed before it
        return got;
      })());
      if (sr) sheet.appendChild(sr);
    }
    if (O) for (const part of [O.mapPart(kit, s, st), O.settingsPart(kit, s, st)]) if (part) sheet.appendChild(part);
    // Setup and results: everything else, an administrator's, off a wall (they lead away or change calibration).
    if (wall) return;
    sheet.appendChild(mk("div", `${C.h};font-size:15px;color:#5eead4;margin-top:20px`, t("Setup and results")));
    const url = s.robot && s.robot.url;
    // The house's robots: add another, remove this one (robovac_fleet.js; an administrator's, never on a wall).
    if (FL) sheet.appendChild(FL.fleetPart(kit, s, robot, reopen, st));
    // Home on an error (robot_home.py): always for a clean PadSpan started, its switch for the others.
    if (B && (drv || url)) sheet.appendChild(B.homePart(kit, s));
    // The robot's address (and its login, when Valetudo asks for one): its boxes.
    const addressBoxes = () => {
      const u = input("url", url, "http://192.168.1.50"), user = input("user", "", t("Valetudo user (only if its login is on)"));
      const pw = input("password", "", t("Password"), "password");
      const row = mk("div", C.row);
      row.append(u, user, pw, button(t("Save"), doing(async () => {
        const args = { url: u.value.trim() };
        if (user.value.trim()) { args.user = user.value.trim(); args.password = pw.value; }
        await call("vacuum_robot_set", args);
        st.edit = false; st.draft = {};
        return true;
      }), true));
      return row;
    };
    // How PadSpan reaches the robot, while neither an address nor a robot through Home Assistant is saved (so a
    // robot running Valetudo, its address given, never shows it); then which robot and what works with it.
    const reach = !!(W && !drv && !url);
    if (reach) sheet.appendChild(W.reachPart(kit, st.robots, addressBoxes, st.draft));
    if (W && drv) sheet.appendChild(W.worksPart(kit, s));
    // In 3D: where its map goes in Furnish, and its photos' switch for each floor's colour (robovac_own.js). Its
    // buttons go to Furnish and press the same buttons there: build("floors") Floors from the robot, else furniture.
    const in3d = O && O.floorsPart ? O.floorsPart(kit, s, W && W.goTo && W.BUILD_PATH
      ? { build: (what) => { closeRobovacCard(); W.goTo(what === "floors" ? W.FLOORS_PATH : W.BUILD_PATH); },
          // Its Rugs and Furniture switches: the house's settings (robot_build_rugs / robot_build_furniture).
          setKind: (key, on) => raw("settings_set", { [key]: !!on }) } : null) : null;
    if (in3d) sheet.appendChild(in3d);
    // Set up without the maker's app (robovac_setup.js): only where the robot can (its driver block's setup block).
    if (S && drv && drv.setup) sheet.appendChild(S.setupPart(kit, s, st));
    // A robot running Valetudo at its address: the status's own setup block (there is no driver block there), naming
    // its rooms from your floor plan where its Valetudo can (robovac_setup.js restSetupPart; brief 2026-12-05 item 2).
    else if (S && !drv && url && s.setup && S.restSetupPart) sheet.appendChild(S.restSetupPart(kit, s, st));
    // Home Assistant's own card for it: the robot through Home Assistant, or Valetudo over MQTT if the link names it.
    const ent = (drv && drv.entity_id) || (s.link && s.link.vacuum_entity);
    if (ent) {
      const a = mk("button", `${C.btn};margin-top:4px`, t("Open in Home Assistant"));
      a.type = "button";
      a.addEventListener("click", (e) => {
        e.stopPropagation();
        const root = document.querySelector("home-assistant") || document.body;
        root.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: ent } }));
      });
      sheet.appendChild(a);
    }

    // Wi-Fi while it cleans (the owner, 2026-11-25: "selectable, and a far lower weight than standing still"):
    // off until turned on here, per house (vacuum_moving.py). A button, not a box: a focused box would stop the redraws.
    // A robot running Valetudo only: through Home Assistant no robot reports its Wi-Fi (robovac_works.js says so).
    if (!drv) {
      const wm = !!(s.robot && s.robot.wifi_moving);
      const wrow = mk("div", C.row);
      const wb = button(t("Collect Wi-Fi while it cleans"), doing(() => call("vacuum_robot_set", { wifi_moving: !wm })), wm);
      wb.setAttribute("role", "switch");
      wb.setAttribute("aria-checked", wm ? "true" : "false");
      wb.setAttribute("data-robovac", "wifi-moving");
      wrow.append(wb, mk("span", "font-size:12px;font-weight:600", wm ? t("On") : t("Off")));
      sheet.appendChild(wrow);
      sheet.appendChild(mk("div", C.muted, t("These readings are taken on the move, count far less than its standing-still ones, and add one small request to the robovac every few seconds while it cleans.")));
      if (wm && !(s.link && s.link.on && s.link.valetudo)) sheet.appendChild(mk("div", C.warn, t("It reads only while the robovac's live position is on, from its map imported from Valetudo.")));
      if (wm && s.robot.wifi_moving_n) sheet.appendChild(mk("div", C.muted, tn(s.robot.wifi_moving_n, "{n} reading kept so far.", "{n} readings kept so far.")));
    }

    // Its cleaning presets, for anyone at an Atlas screen (robovac_atlas.js), wherever it can be started from here.
    if (W && s.presets && s.presets.can_start) sheet.appendChild(W.presetsPart(kit, s, { segments: st.segments, zoneRooms: st.zoneRooms,
      areaMap: st.areaMap, draft: st.draft,
      // A write's answer (robot_area_map: the status with the rooms) brings the rooms tied now and what is left to tie.
      keep: (r) => { if (r && r.zone_rooms) st.zoneRooms = r.zone_rooms; if (r && r.area_map) st.areaMap = r.area_map; } }));

    // ── room location ──
    // Not for a robot its Home Assistant integration cannot send to a spot (robovac_works.js says why), unless
    // earlier runs are still listed, each with its Undo.
    // What the robot found (robovac_found.js): an administrator's too, only while the Beacon program is on.
    if (CU && !st.cleanup) st.cleanup = CU.createCleanupCard({ callWS: (m) => hass.callWS(m), toast: kit.toast, ask: kit.ask, errorText: sayErr });
    kit.openCleanup = CU ? doing(async () => { st.cleanup.node.scrollIntoView?.({ behavior: "smooth", block: "start" }); await st.cleanup.open(); return null; }) : null;
    if (F) { const fp = F.foundPart(kit, s, st); if (fp) sheet.appendChild(fp); }
    // The Cleanup card (cleanup_card.js, the owner, 2026-12-11: "Put that card in both locations"): suspected bad points
    // and receivers, each change careful and undoable. One card kept across redraws, so an open list stays open.
    if (CU) sheet.appendChild(st.cleanup.node);
    // The Beacon improvement program's block (robovac_beacon.js): an administrator's, never on a wall (returned above).
    if (B && s.beacon) { const bp = B.beaconPart(kit, s, st); if (bp) sheet.appendChild(bp); }
    if (drv && !drv.can_run && !(s.runs || []).length) return;
    sheet.appendChild(mk("div", C.h, t("Room location")));
    sheet.appendChild(mk("div", C.muted, t("The robovac drives to spots in each room and stands still while PadSpan listens to the tag on it. Each spot is used the way you choose below. Calibration is backed up before every run, and a run can be undone.")));
    const need = mk("div", "display:flex;flex-direction:column;gap:6px;margin:8px 0");
    const line = (ok, text) => mk("div", "font-size:12px", `${ok ? "✓" : "✗"} ${text}`);

    // The robot's address (and its login, when Valetudo asks for one); its boxes above while nothing is set up.
    // A robot through Home Assistant needs none.
    if (!drv) {
      need.appendChild(line(!!url, url ? t("The robovac's address: {url}", { url }) : t("The robovac's address")));
      if (!url || st.edit || (rs && rs.error === "auth")) {
        if (!reach) need.appendChild(addressBoxes());
      } else {
        need.appendChild(button(t("Change the address or login"), async () => { st.edit = true; render(); }));
      }
    }
    // Its map, imported from Valetudo (the Mapping tab's import, from the robot's address or its map camera).
    // Imported, and still the robot's map now (its dock where the import had it), read with the rooms.
    // Through Home Assistant: imported from its map camera, in either of the link's formats.
    const map = !!(s.link && (drv ? s.link.map : s.link.valetudo)), moved = map && st.mapCheck;
    need.appendChild(line(map && !moved, moved ? say(moved) : drv && W ? (map ? W.HA_LINES.map_ok() : W.HA_LINES.map_missing())
      : map ? t("Its map, imported from Valetudo") : t("Its map: import it from Valetudo on the Mapping tab (Import from a robovac)")));
    // Moved since it was linked (a new map): re-fit it to its floor, on the Mapping tab (robovac_works.js refitLine).
    if (W && (moved === "map_changed" || moved === "map_unknown")) need.appendChild(W.refitLine(kit));
    // The tag stuck on the robot: the walker's tag setting (vacuum_link_set walker_tag).
    const tag = s.tag || {}, heard = tag.address && tag.receivers > 0;
    need.appendChild(line(heard, tag.address
      ? (heard ? tn(tag.receivers, "The tag on the robovac is heard now by {n} receiver", "The tag on the robovac is heard now by {n} receivers")
        : typeof tag.age_s === "number" ? t("The tag on the robovac was last heard {s} s ago", { s: tag.age_s }) : t("The tag on the robovac is not heard"))
      : t("The tag on the robovac")));
    if (!tag.address || !heard) {
      need.appendChild(mk("div", C.warn, t("It must be a fixed-address beacon (iBeacon or Eddystone) stuck on top of the robovac, away from its laser turret. Not an AirTag or a Tile: their addresses keep changing.")));
      const ti = input("tag", tag.address, t("Tag address (AA:BB:…)"));
      const row = mk("div", C.row);
      row.append(ti, button(t("Save"), doing(async () => { await call("vacuum_link_set", { walker_tag: ti.value.trim() }); delete st.draft.tag; return true; }), true));
      need.appendChild(row);
    }
    sheet.appendChild(need);

    // The robot calibration slider (the owner, 2026-11-24: "there needs to be a choice ... the options need to be
    // presented"; 2026-12-11: "a weight slider on card ... how much the calibration is tuned on each run"): picked
    // before the first run, nothing chosen for the owner; changeable any time, earlier runs only by Apply below.
    const level = s.robot && s.robot.level;
    const at = LEVELS.findIndex((l) => l[0] === level);
    sheet.appendChild(mk("div", "font-size:13px;font-weight:700;margin-top:6px", t("Calibration from the robovac")));
    const setLevel = (key) => doing(() => call("vacuum_robot_level_set", { level: key }))();
    const slider = mk("input", "width:100%;max-width:360px;accent-color:#52b788" + (at < 0 ? ";opacity:0.55" : ""));
    slider.type = "range";
    slider.min = "0";
    slider.max = String(LEVELS.length - 1);
    slider.step = "1";
    slider.value = String(at < 0 ? 0 : at);
    slider.setAttribute("aria-label", t("Calibration from the robovac"));
    slider.setAttribute("aria-valuetext", at < 0 ? t("Not chosen yet") : LEVELS[at][1]());
    slider.setAttribute("data-robovac", "level");
    slider.addEventListener("click", (e) => e.stopPropagation());
    slider.addEventListener("change", () => setLevel(LEVELS[Number(slider.value)][0]));
    sheet.appendChild(slider);
    const steps = mk("div", "display:flex;justify-content:space-between;max-width:360px");
    LEVELS.forEach(([key, name], i) => {
      const b = mk("button", "background:none;border:none;padding:2px 4px;cursor:pointer;font-size:12px;color:inherit;"
        + (i === at ? "font-weight:700;text-decoration:underline" : "opacity:0.8"), name());
      b.type = "button";
      b.setAttribute("data-robovac", "level-" + key);
      b.setAttribute("aria-pressed", i === at ? "true" : "false");
      b.addEventListener("click", (e) => { e.stopPropagation(); setLevel(key); });
      steps.appendChild(b);
    });
    sheet.appendChild(steps);
    if (at >= 0) sheet.appendChild(mk("div", C.muted, LEVELS[at][2]()));
    sheet.appendChild(mk("div", C.muted, t("A new point never changes one already there, yours or an earlier run's; only a spot visited again on Medium or Heavy shares its weight between the visits.")));
    if (at < 0) sheet.appendChild(mk("div", C.warn, t("Choose one before the first run.")));
    const ch = s.use_change;
    if (ch) {
      sheet.appendChild(mk("div", "font-size:12px", t("Earlier runs, by this level: {add} points would be added, {remove} taken out, {reweight} counted differently. Nothing changes unless you apply it.",
        { add: ch.add, remove: ch.remove, reweight: ch.reweight })));
      if (ch.old_runs) sheet.appendChild(mk("div", C.muted, tn(ch.old_runs, "{n} run from before this choice existed stays as it is.", "{n} runs from before this choice existed stay as they are.")));
      // 2026-11-27 (third review): a spot whose point the owner deleted by hand never comes back; a run recorded
      // by an earlier version, before its spots were checked for a fallen tag, is never added afresh.
      if (ch.by_hand) sheet.appendChild(mk("div", C.muted, tn(ch.by_hand, "{n} spot whose point you deleted by hand stays out.",
        "{n} spots whose points you deleted by hand stay out.")));
      if (ch.legacy) sheet.appendChild(mk("div", C.muted, tn(ch.legacy,
        "{n} run from an earlier version stays as it is: its spots were never checked for a tag come off the robovac, so none of them is added now.",
        "{n} runs from an earlier version stay as they are: their spots were never checked for a tag come off the robovac, so none of them is added now.")));
      const row = mk("div", C.row);
      row.append(button(t("Apply to earlier runs"), doing(async () => {
        if (!confirm(t("Apply this level to the earlier runs? Calibration is backed up first, and you can undo it here."))) return null;
        return call("vacuum_robot_use_apply", {});
      }, (r) => (r ? t("Earlier runs changed: {added} points added, {removed} taken out.", r.done) : null)), true),
      button(t("Leave them as they are"), doing(() => call("vacuum_robot_use_apply", { leave: true }))));
      sheet.appendChild(row);
    } else if (s.robot && s.robot.applied) {
      const a = s.robot.applied, row = mk("div", C.row);
      row.append(mk("span", "font-size:12px", t("Earlier runs were changed: {added} points added, {removed} taken out.", a)),
        button(t("Undo this change"), doing(() => call("vacuum_robot_use_apply", { undo: true }))));
      sheet.appendChild(row);
    }

    // A run: going, or one to start.
    if (running) {
      const r = s.run;
      sheet.appendChild(mk("div", "font-size:13px;font-weight:700",
        t("Running in {room}: spot {n} of {total}, {added} added, {skipped} skipped", { room: r.at_room || "…", n: r.spot, total: r.spots, added: r.added, skipped: r.skipped })));
      if (r.timer_soon) sheet.appendChild(mk("div", C.warn, t("A Valetudo timer starts the robovac at {time} UTC: the run ends there if it is still going.",
        { time: String(r.timer_soon).slice(11, 16) })));
      sheet.appendChild(button(t("Stop"), doing(() => call("vacuum_run_stop"), t("Stopping: the robovac goes back to its dock")), true));
    } else {
      const row = mk("div", C.row), sel = mk("select", C.input);
      const all = mk("option", null, t("All rooms")); all.value = ""; sel.appendChild(all);
      for (const n of st.rooms || []) { const op = mk("option", null, n); op.value = n; sel.appendChild(op); }
      sel.value = st.room;
      sel.addEventListener("change", () => { st.room = sel.value; });
      const ready = !!((drv ? drv.can_run : url) && map && !moved && tag.address && level && !(rs && rs.error));
      // A kind PadSpan has never driven (driver.tested false): asked once, then sent again with the OK (robovac_works.js).
      const start = () => {
        const args = st.room ? { room: st.room } : {};
        return W ? W.startRun(kit, args, drv && drv.kind) : call("vacuum_run_start", args);
      };
      row.append(sel, button(t("Start a run"), doing(start,
        (r) => (r ? tn(r.run ? r.run.spots : 0, "Run started: {n} spot", "Run started: {n} spots") : null)), true, !ready));
      // A robovac that goes to each spot in its camera patrol (driver.notes "patrol", robot_dreame.DreameDriver.patrols;
      // the owner, 2026-12-15: his P10 spoke at volume 0): said before a run, and while its spoken message (its own switch)
      // is on, one button turns it off. Nothing is changed without that press.
      if (drv && (drv.notes || []).some(n => n && n.code === "patrol")) {
        sheet.appendChild(mk("div", C.warn, t("This robovac reaches each spot of a run in its camera patrol, and that patrol may speak out loud, even with its volume at 0.")));
        const sw = O && O.voicePromptOf ? O.voicePromptOf(O.liveHass(api), drv.entity_id) : null;
        if (sw && sw.st && sw.st.state === "on") {
          const vrow = mk("div", C.row);
          vrow.setAttribute("data-robovac", "patrol-voice");
          vrow.append(mk("span", "font-size:12px;flex:1 1 160px", t("Its setting {name} is on: that is what speaks.", { name: sw.name })),
            button(t("Turn it off"), doing(() => O.liveHass(api).callService("switch", "turn_off", { entity_id: sw.eid }),
              t("Turned off: {name}", { name: sw.name }))));
          sheet.appendChild(vrow);
        }
      }
      sheet.appendChild(row);
    }

    // Find mistakes (the owner, 2026-11-24): receivers the runs' points say are misplaced, on a card of its own.
    if ((s.runs || []).some(r => r.points_kept > 0 || r.stops_kept > 0)) {
      sheet.appendChild(button(t("Find mistakes"), async () => {
        try { (await import(`./robovac_findings.js${_shared}`).catch(() => import(`./robovac_findings.js${new URL(import.meta.url).search}`))).openFindings(api, robot); }
        catch (err) { console.warn("PadSpan: robovac_findings failed to load", err); }
      }));
    }

    // The last run, and every run whose points can still be undone, newest first (each undoable).
    const last = (s.runs || []).find(r => r.state !== "running");
    if (last) {
      const when = String(last.started || "").slice(0, 16).replace("T", " ");
      // A run through Home Assistant (run.via) is taken over by someone or the maker's app, never a Valetudo timer.
      const ended = last.via && W && W.HA_ENDED[last.state] ? W.HA_ENDED[last.state] : ENDED[last.state] || (() => last.state);
      sheet.appendChild(mk("div", `${C.muted};margin-top:8px`, t("Last run, {when} UTC: {added} points added, {skipped} spots skipped, {how}.",
        { when, added: last.added, skipped: last.skipped, how: ended() })));
      if (last.small && last.small.length) sheet.appendChild(mk("div", C.muted, t("Too small for a spot: {rooms}", { rooms: last.small.join(", ") })));
      // The tag fell off (2026-11-27): said plainly, with what was left out and what to do. Nothing else leaves a spot
      // out since the tag counts as on (2026-12-15), and nothing "not confirmed" is said.
      if (last.state === "beacon_off") sheet.appendChild(mk("div", C.warn, tn(last.left_out || 0,
        "The tag seems to have come off the robovac: its readings stopped changing while the robovac moved. The run ended there. The spot it could not trust was left out and never reached calibration; the points it added before stay, and Undo this run takes them out too. Put the tag back on top of the robovac before the next run.",
        "The tag seems to have come off the robovac: its readings stopped changing while the robovac moved. The run ended there. The {n} spots it could not trust were left out and never reached calibration; the points it added before stay, and Undo this run takes them out too. Put the tag back on top of the robovac before the next run.")));
      if (last.error) sheet.appendChild(mk("div", C.warn, say(last.error)));
      if (last.home_failed) sheet.appendChild(mk("div", C.warn, t("It could not be sent back to its dock: send it there yourself.")));
      if (last.undone) sheet.appendChild(mk("div", C.muted, t("Undone: its points were taken out of calibration.")));
      if (last.kept) sheet.appendChild(mk("div", C.muted, tn(last.kept, "{n} spot kept for Find mistakes only.", "{n} spots kept for Find mistakes only.")));
      if (last.averaged && !last.undone) sheet.appendChild(mk("div", C.muted, tn(last.averaged,
        "{n} spot averaged with another run's visit to the same spot.", "{n} spots averaged with other runs' visits to the same spots.")));
    }
    // Stops an earlier version held for "Is the tag still on the robovac?" (2026-11-27 to 2026-12-15). The tag counts as
    // on now and nothing is asked: they are offered to add (vacuum_run.RunEngine.async_confirm), as a clean's earlier
    // readings are (robovac_beacon.js), and left out 7 days after their run if not.
    for (const r of (s.runs || []).filter(x => x.state !== "running" && x.held > 0)) {
      const when = String(r.started || "").slice(0, 16).replace("T", " ");
      sheet.appendChild(mk("div", "font-size:12px;margin-top:10px", tn(r.held, "{n} spot from the run of {when} UTC was held back by an earlier version of PadSpan.",
        "{n} spots from the run of {when} UTC were held back by an earlier version of PadSpan.", { when })));
      sheet.appendChild(mk("div", C.muted, t("PadSpan counts the tag as on the robovac now. Nothing is added until you press; left alone, they are left out 7 days after the run.")));
      const row = mk("div", C.row);
      row.setAttribute("data-robovac", "held-" + r.id);
      row.append(button(t("Add them"), doing(() => call("vacuum_run_confirm", { run_id: r.id, on: true }),
        (res) => (res ? tn(res.added, "Added {n} point", "Added {n} points") : null)), true));
      sheet.appendChild(row);
    }
    // The measured effect of a run, on the owner's own test spots (heldout.py): told, never a gate.
    const effect = (r) => {
      const b = r.accuracy && r.accuracy.before && r.accuracy.before.knn, a = r.accuracy && r.accuracy.after && r.accuracy.after.knn;
      if (!b || !a || b.rooms_right_pc == null || a.rooms_right_pc == null) return null;
      return mk("div", C.muted, t("On your own test spots: rooms right {before} % before this run, {after} % after; typical error {eb} m, then {ea} m.",
        { before: b.rooms_right_pc, after: a.rooms_right_pc, eb: b.median_error_m ?? "?", ea: a.median_error_m ?? "?" }));
    };
    const undoable = (s.runs || []).filter(r => r.state !== "running" && !r.undone && r.points_kept > 0);
    for (const r of undoable) {
      const row = mk("div", C.row), when = String(r.started || "").slice(0, 16).replace("T", " ");
      row.appendChild(mk("span", "font-size:12px", tn(r.points_kept, "{when} UTC, {rooms}: {n} point", "{when} UTC, {rooms}: {n} points",
        { when, rooms: r.room || (r.rooms || []).join(", ") || t("All rooms") })));
      row.appendChild(button(r === last ? t("Undo this run") : t("Undo"), doing(async () => {
        // A spot averaged with another run's visit keeps that visit (vacuum_use.async_take_out).
        if (!confirm(tn(r.points_kept, "Remove the {n} point this run added? Every other calibration point stays as it is.",
          "Remove the {n} points this run added? Every other calibration point stays as it is.")
          + (r.averaged ? " " + t("Where it was averaged with another run's visit, that visit stays.") : ""))) return null;
        return call("vacuum_run_undo", { run_id: r.id });
      }, (res) => (res ? tn(res.removed, "Removed {n} point", "Removed {n} points") : null))));
      sheet.appendChild(row);
      const e = effect(r);
      if (e) sheet.appendChild(e);
    }
  }

  render();
  // Not modal: Home Assistant's own card, opened from it ("Open in Home Assistant"), lies over it and takes Tab.
  if (K) o.release = K.showCard(sheet, { overlay, close: closeRobovacCard, from: api.from || null, modal: false });
  else document.body.appendChild(overlay);
  if (admin) refresh(true);
  return o;
}
