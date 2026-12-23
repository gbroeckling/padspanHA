// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The robovac card's parts for a robot PadSpan reaches through Home Assistant
// (robot_ha.py's drivers: the Dreame family, Roborock, any vacuum entity; the
// "driver" block of ws_vacuum.py _robot_status), and the Mapping block's
// picker. Its words are group robot.
//
//   reachPart  on the card, only while neither an address nor a robot is
//              saved: a robot running Valetudo by its address (the card's own
//              boxes), or any other robot through Home Assistant
//   worksPart  on the card, for a robot through Home Assistant: which robot
//              (Change), and "What works with this robot", feature by feature:
//              ✓, a step with its link, or ✗ with why; then its notes
//   pickPart   Mapping → Layout → Import from a robot vacuum: the robot picked
//              from Home Assistant, and its card ("Open its card"), so a robot
//              never drawn on the Atlas still has one; another robot is picked
//              with the card's Change. It reads nothing until asked, so
//              opening the block sends a robot nothing.
//   startRun   the card's Start a run, with the one-time OK for a kind PadSpan
//              has never driven
//   presetsPart  on the card, an administrator's: the cleaning presets anyone
//              at an Atlas screen starts (robovac_atlas.js), each a set of the
//              robot's own rooms, or, on a robot whose map has none of its own,
//              of your rooms on the floor it is linked to, cleaned as zones; on
//              a robot cleaning Home Assistant's areas, your rooms tied to its
//              rooms there, and the ties PadSpan proposes for its rooms not tied
//              yet, written into Home Assistant only once the owner ticks and
//              confirms them (robot_area_map; the owner, 2026-12-06)
//   refitLine  the card's way to re-fit a robot's map that has moved since it
//              was linked: Mapping → Layout, where robovac_link.js reads it
//              again for its floor
//   REFUSED_MORE, HA_REFUSED, HA_ENDED, HA_LINES, untestedQuestion
//              the card's words for what only these robots give
//   linked     a step's link (robovac_setup.js's Set up uses it too)
//
// Nothing here is drawn on a wall: the card draws only the robot's state
// there. Calls only vacuum_robot_status, vacuum_robot_set, vacuum_run_start
// (the OK's resend) and robot_area_map (the ties, confirmed); robovac_card.js
// is imported only when "Open its card" is pressed.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));

// The step link that means "Mapping → Layout → Import from a robot vacuum" (robot_ha.py rows), and where it goes
// from a screen that is not the Mapping tab.
export const IMPORT_LINK = "padspan:import";
export const IMPORT_PATH = "/padspan-ha?view=maps&tab=rooms";
// The card's Build furniture from its map and Floors from the robot (robovac_own.js floorsPart): Mapping → Furnish,
// building them (panel.js _robotBuildLink).
export const BUILD_PATH = "/padspan-ha?view=maps&tab=furnish&robot=build";
export const FLOORS_PATH = "/padspan-ha?view=maps&tab=furnish&robot=floors";
const LINK = "color:#52b788;font-size:12px;text-decoration:underline;cursor:pointer";

// Each row's feature (robot_ha.py HaVacuumDriver.rows).
const FEATURE = {
  controls: () => t("Start, Pause and Dock"), map: () => t("Its map as a floor plan"), live: () => t("The robovac on the maps"),
  runs: () => t("Room location runs"), find: () => t("Find mistakes"), wifi_stop: () => t("Wi-Fi at each stop"),
  wifi_moving: () => t("Wi-Fi while it cleans"), beacon: () => t("Beacon improvement program"),
  names: () => t("Naming its rooms from your floor plan"),
  rooms: () => t("Its rooms tied to your areas"),
};
// A row's step: one thing for the owner to do, with its link.
const STEP = {
  import_map: (d) => t("Import its map from {camera}: Mapping → Layout → Import from a robovac", { camera: d.camera || "…" }),
  map_not_ready: () => t("Its map is not in Home Assistant yet: pair it in its app and let it map the house once."),
  live_off: () => t("Turn on its place on the maps: Mapping → Layout → Import from a robovac"),
  give_address: () => t("For runs, Wi-Fi, Beacon readings and naming its rooms, use its own address:"),
  needs_custom_map: () => t("Its map needs Roborock Custom Map, from HACS"),
  // Runs on a Xiaomi or Roborock robot: its map and place from Xiaomi Cloud Map Extractor's camera (robot_zones.py).
  needs_extractor: () => t("Runs need its map and place from Xiaomi Cloud Map Extractor, from HACS, then imported: Mapping → Layout → Import from a robovac"),
  first_run: () => t("After its first room location run"),
  // Its rooms in Home Assistant not tied to an area there: left out of a room clean (robot_ha.py rooms_tied).
  rooms_untied: (d) => {
    const r = d.rooms_tied || {}, names = (r.untied || []).join(", ") || "…";
    return t("{n} of its {of} rooms are tied to your areas. Not yet: {names}. Tie them in Home Assistant: open the robovac, then Clean areas.",
      { n: r.tied ?? "?", of: r.of ?? "?", names });
  },
};
// Why a row is ✗.
const WHY = {
  no_position_in_ha: () => t("Its Home Assistant integration does not say where the robovac is."),
  no_goto_in_ha: () => t("Its Home Assistant integration cannot send it to a spot."),
  no_map_in_ha: () => t("Its Home Assistant integration has no map PadSpan can read."),
  no_wifi_in_ha: () => t("Its Home Assistant integration does not report the robovac's Wi-Fi signal."),
};
// A row's note, and the robot's own notes (driver.notes [{code, s}]).
const NOTE = {
  json_camera_hint: () => t("For runs on its real walls, turn on its \"Map data\" camera in Home Assistant, then import its map from that camera."),
  map_other: () => t("The robovac is on another of its maps than the one imported."),
};
const NOTES = {
  cloud: (n) => t("Its map and place come through its maker's cloud, about every {s} s. PadSpan reads them from Home Assistant and sends nothing to any cloud itself.", { s: n.s ?? "?" }),
  schedules: () => t("A schedule in the maker's app can still start the robovac during a run; the run then ends."),
  patrol: () => t("It goes to each spot of a room location run in its camera patrol, which may speak out loud whatever its volume."),
};
// How far PadSpan goes with each robot in Home Assistant's list (robot_ha.py profile tier), best first.
export const TIER = { runs: () => t("room location runs"), live: () => t("map and live place"), card: () => t("card only") };
const RANK = { runs: 0, live: 1, card: 2 };

/** The codes only a robot through Home Assistant gives (vacuum_run.py RunRefused, RobotError), in words: the card's
 *  own REFUSED first, then these. */
export const REFUSED_MORE = {
  no_runs: () => t("This robovac's Home Assistant integration cannot send it to a spot, so it cannot do room location runs."),
  no_entity: () => t("Pick the robovac in Home Assistant first."),
  unavailable: () => t("Home Assistant says the robovac is unavailable."),
  mode_not_set: () => t("Home Assistant can't set the robovac's cleaning mode right now, so this clean was not started. Set the mode in the robovac's own app, or pick Last used under New cleans start as."),
  robot_busy: () => t("The robovac is busy (cleaning, paused or on its way home): let it finish or dock it first."),
  map_other_robot: () => t("Its map was imported from another robovac's camera: import this robovac's map."),
  map_saved_frame: () => t("That is one of its saved maps: import its live map (the map camera without a number); saved maps are in another frame."),
  map_unknown: () => t("PadSpan cannot tell whether the robovac's map is still the one imported: import its map again."),
  // A robot with no map yet (plan §13-§14: an unpaired or new robot, or a mapping run cut short), said plainly.
  map_not_ready: () => t("The robovac has no map yet: let it finish a mapping run in its app, then read its camera again."),
  not_vacuum: () => t("Pick one of Home Assistant's vacuum entities."),
  ha_refused: () => t("Home Assistant could not pass that on to the robovac."),
  not_supported: () => t("Its Home Assistant integration has no such button."),
  no_scan: () => t("This robovac can't list the Wi-Fi networks it hears, so the scan can't be turned on."),
  no_status: () => t("Home Assistant shows no status sensor for this robovac."),
  not_docked: () => t("Let the robovac sit on its dock first, so PadSpan knows where the dock is."),
  // A room location run needs a charged robot on a powered dock (the owner's P10 ran flat after mapping on an
  // unpowered dock, 2026-11-27), and a robot sending nothing new while it should be moving is not answering.
  not_charging: () => t("A room location run needs the robovac charging on its dock: check that the dock has power and the robovac sits on it."),
  battery_low_run: () => t("A room location run needs the robovac at 40 % or more: let it charge on its dock first."),
  robot_silent: () => t("The robovac has sent nothing new for a few minutes while Home Assistant says it is moving: it may be off, stuck or out of battery."),
  preset_stale: () => t("Some of that preset's rooms are no longer on the robovac's map: set it up again."),
  // Naming its rooms from the card's Set up (robovac_setup.js; ws_robot_setup "names").
  map_not_saved: () => t("The robovac has not saved its map yet, so its rooms can't be named: let it finish a mapping run on its dock."),
  segment_gone: () => t("One of those rooms is no longer on the robovac's map: check the list again."),
  rooms_changed: () => t("The robovac's rooms have changed since the list was drawn: check the list again."),
  map_edit_unseen: () => t("The robovac has not shown that change on its map yet: open its card again in a minute, or make the change in its app."),
  // What a robot running Valetudo at its address refused, by its own sentence (robot_valetudo_names.py refusal).
  not_adjacent: () => t("Those rooms don't touch on the robovac's map, so it can't merge them."),
  split_not_at_wall: () => t("The robovac refused the split: both ends of the line have to meet the walls around that room. Split it in Valetudo instead."),
  split_too_small: () => t("The robovac refused the split: one of the two parts would be too small."),
  map_edit_failed: () => t("The robovac refused that change to its map. Make it in Valetudo instead."),
};
/** Words that differ for a robot through Home Assistant (its map comes from its map camera, never from Valetudo). */
export const HA_REFUSED = { no_map: () => t("Import the robovac's map from its map camera first.") };
export const HA_ENDED = { taken_over: () => t("ended: someone, or a schedule in the maker's app, took the robovac over") };
export const HA_LINES = {
  map_ok: () => t("Its map, imported from its map camera"),
  map_missing: () => t("Its map: import it from its map camera on the Mapping tab (Import from a robovac)"),
};

/** The one-time OK before the first room location run of a kind PadSpan has never driven (driver.tested false). */
export function untestedQuestion(kind) {
  const q = t("PadSpan has not driven a robovac of this kind itself yet. It sends it to one spot at a time and ends the run the moment anything looks wrong; calibration is backed up first and the run can be undone. Start?");
  // How the Dreame integration's go-to reaches a spot without a cruise capability (dreame/device.py:2285-2325).
  return kind === "dreame" ? q + "\n\n" + t("Some robovacs of this kind reach a spot by cleaning a 10 cm square there at the quietest suction, or by mopping it at low water on a robovac without a self-washing dock; Home Assistant's Dreame integration puts the settings back afterwards.") : q;
}

/** The card's Start a run: refused as a kind PadSpan has never driven (untested), it asks once and sends it again
 *  with the OK (vacuum_run_start ok_untested). Answered No: null, and nothing more is sent. */
export async function startRun(kit, args, kind) {
  try { return await kit.call("vacuum_run_start", args); } catch (e) {
    if (!(e && e.code === "untested")) throw e;
    if (!confirm(untestedQuestion(kind))) return null;
    return kit.call("vacuum_run_start", { ...args, ok_untested: true });
  }
}

const sorted = (robots) => (Array.isArray(robots) ? robots : [])
  .map((r, i) => [r, i]).sort((a, b) => ((RANK[a[0].tier] ?? 3) - (RANK[b[0].tier] ?? 3)) || a[1] - b[1]).map(([r]) => r);
const label = (r) => `${r.name || r.entity_id} · ${TIER[r.tier] ? TIER[r.tier]() : r.tier || ""}`;

/** The card, when the robot's map has moved since it was linked (map_check map_changed or map_unknown: a robot can
 *  make a new map): re-fit it. On the Mapping tab the block opens and reads the robot's map again for the link's
 *  floor (robovac_link.js refitPart); from anywhere else, the Layout tab with ?robot=refit (panel.js) does the same. */
export function refitLine(kit) {
  const a = kit.mk("a", LINK, t("Re-fit its map to its floor: Mapping → Layout → Import from a robovac"));
  a.href = IMPORT_PATH + "&robot=refit";
  a.setAttribute("data-robovac", "refit");
  a.addEventListener("click", (e) => {
    e.preventDefault(); e.stopPropagation();
    if (kit.close) kit.close();
    if (kit.api && typeof kit.api.openImport === "function") kit.api.openImport({ refit: true, robot: kit.robot });
    else goTo(a.href);
  });
  const row = kit.mk("div", "margin-top:2px");
  row.appendChild(a);
  return row;
}

/** Home Assistant's own router, as the panel opens one of its pages (rooms.js _haLink), else a plain load. */
export function goTo(path) {
  try { history.pushState(null, "", path); window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } })); }
  catch (_) { try { window.location.assign(path); } catch (__) { /* stays here */ } }
}

/** A step's link: a page of Home Assistant's (/config/...), HACS in a new tab (https://), or the Mapping tab's
 *  import (IMPORT_LINK: the host's own way there when it has one, kit.api.openImport, handed `opts`, such as the
 *  robot's map camera to read). Anything else stays text. */
export function linked(kit, link, text, opts) {
  const ok = typeof link === "string" && (link === IMPORT_LINK || link.startsWith("/config/") || link.startsWith("https://"));
  if (!ok) return kit.mk("div", kit.C.muted, text);
  const a = kit.mk("a", LINK, text);
  a.href = link === IMPORT_LINK ? IMPORT_PATH : link;
  if (link.startsWith("https://")) { a.target = "_blank"; a.rel = "noopener noreferrer"; }
  else a.addEventListener("click", (e) => {
    e.preventDefault(); e.stopPropagation();
    if (kit.close) kit.close();
    if (link === IMPORT_LINK && kit.api && typeof kit.api.openImport === "function") kit.api.openImport({ ...(opts || {}), robot: kit.robot });
    else goTo(a.href);
  });
  const row = kit.mk("div", "margin-top:2px");
  row.appendChild(a);
  return row;
}

/**
 * The card, while neither an address nor a robot through Home Assistant is saved: the two ways PadSpan reaches a
 * robot. kit: the card's {mk, button, doing, call, C}; robots: the status's list (robot_ha.py vacuum_entities);
 * boxes(): the card's own address and login boxes; draft: what was picked, kept while the card redraws.
 */
export function reachPart(kit, robots, boxes, draft) {
  const { mk, button, doing, call, C } = kit;
  const box = mk("div", null);
  box.setAttribute("data-robovac", "reach");
  box.appendChild(mk("div", C.h, t("How PadSpan reaches the robovac")));
  box.appendChild(mk("div", "font-size:12px;font-weight:600;margin-top:4px", t("A robovac running Valetudo: its address")));
  box.appendChild(boxes());
  const list = sorted(robots);
  if (!list.length) return box;
  box.appendChild(mk("div", "font-size:12px;font-weight:600;margin-top:8px", t("Any other robovac: through Home Assistant")));
  const row = mk("div", C.row), sel = mk("select", C.input);
  const none = mk("option", null, t("Pick the robovac in Home Assistant"));
  none.value = "";
  sel.appendChild(none);
  for (const r of list) { const o = mk("option", null, label(r)); o.value = r.entity_id; sel.appendChild(o); }
  sel.value = draft.entity || "";
  sel.addEventListener("change", () => { draft.entity = sel.value; });
  row.append(sel, button(t("Use this one"), doing(async () => {
    const entity = sel.value;
    if (!entity) return null;
    await call("vacuum_robot_set", { entity });
    delete draft.entity;
    return null;
  }), true));
  box.appendChild(row);
  return box;
}

/** The card, for a robot through Home Assistant (status.driver): which one, Change, and what works with it. */
export function worksPart(kit, s) {
  const { mk, button, doing, call, C } = kit;
  const d = s.driver;
  const box = mk("div", null);
  box.setAttribute("data-robovac", "works");
  const via = mk("div", C.row);
  via.append(mk("span", "font-size:12px", t("Through Home Assistant: {entity}", { entity: d.name || d.entity_id })),
    button(t("Change"), doing(async () => { await call("vacuum_robot_set", { entity: "" }); return null; })));
  box.appendChild(via);
  box.appendChild(mk("div", C.h, t("What works with this robovac")));
  const said = new Set();   // a step several rows share (its address, Roborock Custom Map) is said once
  for (const r of d.rows || []) {
    const mark = r.state === "yes" ? "✓" : r.state === "step" ? "→" : "✗";
    const line = mk("div", "font-size:12px;margin-top:6px", `${mark} ${FEATURE[r.feature] ? FEATURE[r.feature]() : r.feature}`);
    line.setAttribute("data-row", String(r.feature));
    box.appendChild(line);
    if (r.state === "no" && r.why) box.appendChild(mk("div", C.muted, WHY[r.why] ? WHY[r.why]() : String(r.why)));
    if (r.state === "step" && r.why && !said.has(r.why)) {
      said.add(r.why);
      if (r.why === "give_address") {
        // One tap: the robot's own address (a robot running Valetudo over MQTT), so the address wins from then on.
        const row = mk("div", C.row);
        row.appendChild(mk("span", C.muted, STEP.give_address()));
        if (d.suggest_url) row.appendChild(button(t("Use {url}", { url: d.suggest_url }),
          doing(async () => { await call("vacuum_robot_set", { url: d.suggest_url }); return null; }), true));
        box.appendChild(row);
      } else box.appendChild(linked(kit, r.link, STEP[r.why] ? STEP[r.why](d) : String(r.why),
        r.why === "import_map" && d.camera ? { camera: d.camera } : undefined));
    }
    if (r.note === "json_camera_hint") box.appendChild(linked(kit, d.device_url, NOTE.json_camera_hint()));
    else if (r.note) box.appendChild(mk("div", C.muted, NOTE[r.note] ? NOTE[r.note]() : String(r.note)));
  }
  for (const n of d.notes || []) box.appendChild(mk("div", `${C.muted};margin-top:6px`, NOTES[n.code] ? NOTES[n.code](n) : String(n.code)));
  return box;
}

/** The most presets a robot keeps (ws_vacuum.py vacuum_robot_set). */
export const PRESETS_MAX = 12;

/**
 * The card's "Cleaning presets" (an administrator's; the card never draws it on a wall): the presets as stored, each
 * with Delete, and a new one from the robot's own rooms (its map's segments) or, where its map has none, from your
 * rooms on the floor it is linked to (zone_rooms), cleaned as zones (plan §16). Every save sends the whole list.
 * kit: the card's {mk, button, doing, call, C, toast, ask}; s: the status; got: {segments, zoneRooms, areaMap, draft,
 * keep}, the card's own copies (kept from the last answer that had them, since its later reads leave them out), and
 * keep(answer), which keeps them from an answer that has them.
 */
export function presetsPart(kit, s, got) {
  const { mk, button, doing, call, C } = kit;
  const p = (s && s.presets) || {};
  const box = mk("div", null);
  box.setAttribute("data-robovac", "presets");
  box.appendChild(mk("div", C.h, t("Cleaning presets")));
  box.appendChild(mk("div", C.muted, t("Anyone at a screen with Robovac ticked in its ⋯ list can start these with a tap. Full house is always there, and asks first.")));
  // Through Home Assistant's own room cleaning (can_areas, 2026-12-01): your rooms that are Home Assistant's areas.
  const areas = !!p.can_areas && !p.can_rooms && !p.can_zones;
  if (!p.can_rooms && !p.can_zones && !areas) {
    box.appendChild(mk("div", `${C.muted};margin-top:4px`, t("This robovac can't clean single rooms from here: only Full house is offered.")));
    return box;
  }
  // Its rooms in Home Assistant not tied to an area yet: the ties PadSpan proposes, to tick and confirm.
  if (areas) { const ties = tiesPart(kit, got); if (ties) box.appendChild(ties); }
  const segs = Array.isArray(got.segments) ? got.segments : null;
  const zones = Array.isArray(got.zoneRooms) ? got.zoneRooms : null;
  // The robot's own rooms while its map has some; else your rooms, as zones (never the two in one preset).
  const kind = p.can_rooms && segs && segs.length ? "segments" : (p.can_zones || areas) && zones && zones.length ? "rooms" : null;
  const list = Array.isArray(p.list) ? p.list : [];
  const stored = (x) => (Array.isArray(x.rooms) && x.rooms.length ? { id: x.id, name: x.name, rooms: x.rooms }
    : { id: x.id, name: x.name, segments: x.segments || [] });
  for (const x of list) {
    const row = mk("div", C.row);
    row.setAttribute("data-preset", String(x.id || ""));
    row.appendChild(mk("span", "font-size:12px;font-weight:700", String(x.name || "")));
    const parts = mk("span", "font-size:12px");
    parts.appendChild(mk("span", null, "— "));
    let first = true;
    const add = (text, gone, why) => {
      if (!first) parts.appendChild(mk("span", null, ", "));
      first = false;
      parts.appendChild(mk("span", gone ? "text-decoration:line-through;color:#94a3b8" : null, text));
      if (gone) parts.appendChild(mk("span", C.muted, " " + why));
    };
    if (Array.isArray(x.rooms) && x.rooms.length) {
      for (const r of x.rooms) add(String(r), !!(zones && !zones.includes(r)), areas ? t("(not tied to any of the robovac's rooms in Home Assistant)") : t("(no longer one of this floor's rooms)"));
    } else {
      for (const g of x.segments || []) {
        const seg = segs ? segs.find(q => String(q.id) === String(g.id)) : null;
        add(seg ? (seg.room || seg.name || String(g.id)) : (g.name || String(g.id)), !!(segs && !seg), t("(gone from the robovac's map)"));
      }
    }
    row.appendChild(parts);
    row.appendChild(button(t("Delete"), doing(() => call("vacuum_robot_set", { presets: list.filter(y => y !== x).map(stored) }),
      t("Presets saved"))));
    box.appendChild(row);
  }
  if (!kind) {
    const tieable = !!(got.areaMap && Array.isArray(got.areaMap.ties) && got.areaMap.ties.length);
    box.appendChild(mk("div", `${C.muted};margin-top:4px`, areas
      ? (tieable ? t("None of your rooms is tied to one of the robovac's rooms in Home Assistant yet.")
        : t("None of your rooms is tied to one of the robovac's rooms in Home Assistant yet: in Home Assistant, open the robovac, then Clean areas, to tie them."))
      : p.can_zones
      ? t("Its rooms come from the floor the robovac is linked to: link the robovac's map to a floor first.")
      : t("Its rooms come from the robovac's map: open this card again once the robovac's map is read.")));
    return box;
  }
  if (list.length >= PRESETS_MAX) return box;
  // A new one: its name and its rooms, kept in the card's draft while the card is drawn again.
  const draft = got.draft || {};
  const ticks = new Set(Array.isArray(draft.presetRooms) ? draft.presetRooms : []);
  box.appendChild(mk("div", "font-size:13px;font-weight:700;margin-top:8px", t("New preset")));
  if (kind === "rooms" && areas) box.appendChild(mk("div", C.muted, t("A preset is cleaned through Home Assistant's own room cleaning, so its rooms are your rooms tied to one of the robovac's rooms there.")));
  else if (kind === "rooms") box.appendChild(mk("div", C.muted, t("This robovac's map has no rooms of its own, so a preset is cleaned as zones drawn from your rooms on the floor it is linked to.")));
  const name = mk("input", C.input);
  name.type = "text"; name.placeholder = t("Preset name"); name.maxLength = 40; name.value = draft.presetName || "";
  name.setAttribute("data-robovac", "preset-name");
  name.addEventListener("keydown", (e) => e.stopPropagation());
  name.addEventListener("input", () => { draft.presetName = name.value; });
  const nameRow = mk("div", C.row);
  nameRow.appendChild(name);
  box.appendChild(nameRow);
  box.appendChild(mk("div", "font-size:12px;font-weight:600;margin-top:4px",
    kind === "rooms" && !areas ? t("Its rooms (cleaned as zones drawn from your rooms)") : t("Its rooms")));
  const options = kind === "rooms" ? zones.map(r => ({ key: String(r), label: String(r), robot: "" }))
    : segs.map(g => ({ key: String(g.id), label: g.room || g.name || String(g.id), robot: g.room && g.name && g.name !== g.room ? g.name : "" }));
  for (const op of options) {
    const lab = mk("label", "display:flex;align-items:center;gap:6px;font-size:12px;margin:4px 0;min-height:28px;cursor:pointer");
    const cb = mk("input", null);
    cb.type = "checkbox"; cb.checked = ticks.has(op.key);
    cb.setAttribute("data-room", op.key);
    cb.addEventListener("change", () => {
      if (cb.checked) ticks.add(op.key); else ticks.delete(op.key);
      draft.presetRooms = [...ticks];
    });
    lab.append(cb, mk("span", null, op.label));
    if (op.robot) lab.appendChild(mk("span", C.muted, op.robot));
    box.appendChild(lab);
  }
  const row = mk("div", C.row);
  row.appendChild(button(t("Save presets"), async () => {
    const n = String(name.value || "").trim();
    const picked = options.filter(op => ticks.has(op.key));
    if (!n) { kit.toast(t("Give the preset a name."), true); return; }
    if (!picked.length) { kit.toast(t("Pick at least one room."), true); return; }
    // Each robot room with its name and its floor as the robot's map gives them (null where it gives none): a start
    // refuses the preset once that id is another room: split, joined or mapped again (robot_presets.room_changed).
    const seg = (key) => segs.find(g => String(g.id) === key) || {};
    const next = kind === "rooms" ? { name: n, rooms: picked.map(op => op.key) }
      : { name: n, segments: picked.map(op => ({ id: op.key, name: String(seg(op.key).name || ""),
        area: typeof seg(op.key).area === "number" ? seg(op.key).area : null })) };
    await doing(async () => {
      const r = await call("vacuum_robot_set", { presets: [...list.map(stored), next] });
      delete draft.presetName; delete draft.presetRooms;
      return r;
    }, t("Presets saved"))();
  }, true));
  box.appendChild(row);
  return box;
}

/**
 * A robot cleaning Home Assistant's areas: its rooms in Home Assistant no area has yet, each tied to the area PadSpan
 * matched it to (the status's area_map.ties, ws_robot_areas.py: by name, else by its linked map), each ticked, and
 * "Tie them in Home Assistant", asked once more with every tie it writes (the owner, 2026-12-06: written only once the
 * owner confirms). Nothing is written without that press and its yes. A room of yours the robot has no room for gets
 * no tie and no word (the owner, 2026-12-06: no change for the pantry). null when nothing is proposed.
 */
function tiesPart(kit, got) {
  const { mk, button, doing, call, C } = kit;
  const ties = got.areaMap && Array.isArray(got.areaMap.ties) ? got.areaMap.ties : [];
  if (!ties.length) return null;
  const draft = got.draft || {};
  const key = (x) => `${x.segment_id}\u0000${x.area_id}`;
  const off = new Set(Array.isArray(draft.tiesOff) ? draft.tiesOff : []);
  const box = mk("div", null);
  box.setAttribute("data-robovac", "area-ties");
  box.appendChild(mk("div", "font-size:13px;font-weight:700;margin-top:8px", t("Its rooms in Home Assistant")));
  box.appendChild(mk("div", C.muted, t("Home Assistant cleans one of your rooms only through the robovac's rooms tied to it there. These aren't tied yet, and PadSpan matched them to your areas: untick any that's wrong, then tie them in Home Assistant.")));
  const line = (x) => t("{robot} → {area}", { robot: x.segment || x.segment_id, area: x.area });
  for (const x of ties) {
    const lab = mk("label", "display:flex;align-items:center;gap:6px;font-size:12px;margin:4px 0;min-height:28px;cursor:pointer");
    const cb = mk("input", null);
    cb.type = "checkbox"; cb.checked = !off.has(key(x));
    cb.setAttribute("data-tie", key(x));
    cb.addEventListener("change", () => {
      if (cb.checked) off.delete(key(x)); else off.add(key(x));
      draft.tiesOff = [...off];
    });
    lab.append(cb, mk("span", null, line(x)));
    if (x.group) lab.appendChild(mk("span", C.muted, String(x.group)));
    if (x.by === "map") lab.appendChild(mk("span", C.muted, t("(matched on its map)")));
    box.appendChild(lab);
  }
  const row = mk("div", C.row);
  row.appendChild(button(t("Tie them in Home Assistant"), async () => {
    const picked = ties.filter(x => !off.has(key(x)));
    if (!picked.length) { kit.toast(t("Pick at least one room."), true); return; }
    const q = t("Tie these in Home Assistant?\n\n{list}\n\nHome Assistant keeps them with the robovac, and you can change them there: open the robovac, then Clean areas.",
      { list: picked.map(line).join("\n") });
    const yes = kit.ask ? await kit.ask(q, t("Tie them")) : confirm(q);
    if (yes !== true) return;
    await doing(async () => {
      const r = await call("robot_area_map", { ties: picked.map(x => ({ segment_id: x.segment_id, area_id: x.area_id })), confirm: true });
      delete draft.tiesOff;
      if (got.keep) got.keep(r);
      return picked.length;
    }, (n) => tn(n, "Tied {n} room in Home Assistant", "Tied {n} rooms in Home Assistant"))();
  }, true));
  box.appendChild(row);
  return box;
}

/** "Open its card" from the Mapping tab: the robovac card with the panel's api; its import link opens this block. */
async function openCard(ctx, P) {
  P.s = null;   // the card may change the robot: asked again once it closes (it said "Pick it" again until 2026-11-29)
  try {
    const RC = await import(`./robovac_card.js${_shared}`).catch(() => import(`./robovac_card.js${new URL(import.meta.url).search}`));
    RC.openRobovacCard({
      hass: ctx.hass, kiosk: !!ctx.state.kioskMode, toast: (m, bad) => ctx.toast(m, bad),
      // {refit: true}: the robot's map moved; the block reads it again for its floor (robovac_link.js refitPart).
      // {camera}: the robot's map camera, picked in the block's camera list for its read.
      openImport: (o) => {
        const v = ctx.state._vacuumImport;
        // The camera kept for the robot whose card handed it (camRobot): the block's change to that robot keeps it.
        if (v) { v.open = true; if (o && o.refit) v.refit = true; if (o && o.camera) { v.cam = o.camera; v.camRobot = String(o.robot || "1"); } }
        ctx.actions.renderRooms();
      },
      onClose: () => { if (current(ctx, P) && !P.s && !P.busy && P.box && P.box.isConnected !== false) readPick(ctx, P); },
      // The block's robot (vacuum_import.js robotCtx, robot_fleet.py): its card; robot 1's names none.
    }, { lines: [], ...(ctx._robot ? { robot: ctx._robot } : {}) });
  } catch (err) { console.warn("PadSpan: robovac_card failed to load", err); }
}

/**
 * Mapping → Layout → Import from a robot vacuum, in its open block (vacuum_import.js mounts it lazily): the robot
 * picked from Home Assistant, and its card. ctx: the panel's view context; box: where it draws, again on every
 * redraw of the Rooms card (its state is ctx.state._robotPick, so nothing is read again).
 */
export function pickPart(ctx, box) {
  // One robot's (review 2026-12-01): the block's robot changed (vacuum_import.js robotCtx), a new one, read afresh.
  let P = ctx.state._robotPick;
  if (!P || P.robot !== (ctx._robot || "1")) P = ctx.state._robotPick = { s: null, busy: false, err: "", robot: ctx._robot || "1" };
  P.box = box;
  drawPick(ctx, P);
}

/** P is still the block's (its robot not changed since): only then is it drawn or its camera handed on. */
const current = (ctx, P) => ctx.state._robotPick === P;

const caller = (ctx) => (type, data) => ctx.actions.wsCall(`padspan_ha/${type}`, data || {});
const pickWhy = (ctx, e) => (e && REFUSED_MORE[e.code] ? REFUSED_MORE[e.code]()
  : ctx.helpers.errorText ? ctx.helpers.errorText(e) : String((e && e.message) || e));

/** The robot picked, its map camera handed to the block's camera list (st.cam) unless one is picked there already. */
function pickCamera(ctx, s) {
  const v = ctx.state._vacuumImport, camera = s && s.driver && s.driver.camera;
  if (!v || !camera || v.cam) return;
  v.cam = camera;
  v.camRobot = ctx._robot || "1";               // the block's robot's camera (vacuum_import.js keeps it only for it)
  ctx.actions.renderRooms();
}

/** Read which robot is picked (asked: "Pick it from Home Assistant", or the robot's card closed). */
async function readPick(ctx, P) {
  const call = caller(ctx);
  P.busy = true; P.err = ""; drawPick(ctx, P);
  try { P.s = await call("vacuum_robot_status", { rooms: true }); } catch (e) { P.err = pickWhy(ctx, e); }
  P.busy = false;
  if (!current(ctx, P)) return;              // another robot shown meanwhile: never drawn over it
  drawPick(ctx, P);
  pickCamera(ctx, P.s);
}

function drawPick(ctx, P) {
  const { el } = ctx.helpers;
  const box = P.box;
  while (box.firstChild) box.removeChild(box.firstChild);
  box.setAttribute("data-robovac", "pick");
  const read = () => readPick(ctx, P);
  const call = caller(ctx);
  const set = async (entity) => {
    P.busy = true; P.err = ""; drawPick(ctx, P);
    try { P.s = await call("vacuum_robot_set", { entity }); } catch (e) { P.err = pickWhy(ctx, e); }
    P.busy = false;
    if (!current(ctx, P)) return;
    drawPick(ctx, P);
    pickCamera(ctx, P.s);
  };
  const muted = (text) => el("span", { class: "muted", style: "font-size:11px" }, text);
  const row = (kids) => el("div", { style: "display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12px" }, kids);
  box.appendChild(row([el("b", {}, t("Your robovac")),
    P.s ? null : el("button", { class: "btn inline", "data-robovac": "pick-read", onclick: () => { if (!P.busy) read(); } }, t("Pick it from Home Assistant")),
    el("button", { class: "btn inline", "data-robovac": "open-card", onclick: () => openCard(ctx, P) }, t("Open its card"))]));
  if (P.busy) box.appendChild(muted(t("Reading the robovac…")));
  if (P.err) box.appendChild(muted(P.err));
  const s = P.s;
  if (!s || P.busy) return;
  const url = s.robot && s.robot.url, d = s.driver;
  if (url) { box.appendChild(muted(`${t("A robovac running Valetudo: its address")} ${url}`)); return; }
  // A robot picked: which one (another is picked with Change, on its card).
  if (d) {
    box.appendChild(row([el("span", {}, t("Through Home Assistant: {entity}", { entity: d.name || d.entity_id })),
      d.tier && TIER[d.tier] ? muted(TIER[d.tier]()) : null]));
    return;
  }
  const list = sorted(s.robots);
  if (!list.length) { if (Array.isArray(s.robots)) box.appendChild(muted(t("Home Assistant shows no robovac."))); return; }
  const sel = el("select", { style: "font-size:12px;max-width:280px" });
  sel.appendChild(el("option", { value: "" }, t("Pick the robovac in Home Assistant")));
  for (const r of list) sel.appendChild(el("option", { value: r.entity_id }, label(r)));
  box.appendChild(row([sel, el("button", { class: "btn inline primary", "data-robovac": "pick-use",
    onclick: () => { if (sel.value && !P.busy) set(sel.value); } }, t("Use this one"))]));
}
