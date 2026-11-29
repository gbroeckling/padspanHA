// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The robovac card's "Set up" step (robot_driver_plan.md §15; the owner, 2026-11-27: "I need most of this to work
// without the mova app"). Once the robot is paired in its maker's app, the rest is done here, in order:
//
//   1. Map this floor     the robot sent to map the floor it sits on, only while it charges on its dock with
//                         enough battery (the server's leave-dock rule, said before the button is pressed); its
//                         progress while it maps; then whether it saved its map, with Map again when it stopped
//                         away from its dock (the owner's P10 ran flat there on 2026-11-27 and saved nothing).
//                         Mapping again over a saved map is asked with what it can cost.
//   2. Name the rooms     with its map lined up on the floor, and still lined up (the card's map check), each of the
//      from your plan     robot's own rooms gets the room of the floor plan it lies in, checked in a list, then
//                         renamed on the robot. A robot whose map has no rooms of its own is told its rooms come
//                         from the plan, cleaned as zones (§16).
//   3. Presets            the cleaning presets on this card, made of those rooms
//
// Drawn only where the status's driver block has a "setup" block (robot_dreame.DreameDriver.map_state; the WP5
// note of robot_contracts.md, §25), on the card an administrator opens, never on a wall (the card draws only the
// robot's state there). Calls only the robot_setup command (ws_robot_setup.py: map, names). Its words are group robot.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
// The step link to Mapping → Layout → Import from a robot vacuum, and the robot's other words.
const W = await import(`./robovac_works.js${new URL(import.meta.url).search}`).catch(() => null);

// vacuum_run.RUN_MIN_BATTERY: the battery a robot leaves its dock with, to map as for a run (robovac_works.js says
// the same 40 for a run).
const RUN_MIN_BATTERY = 40;

/** Why the robot can't be sent to map now (setup.can_map, or the server's refusal of "map"), in a mapping's words:
 *  the leave-dock rule a room location run keeps (vacuum_run.RobotDriver.leave_dock_refusal), said for mapping. */
export const MAP_REFUSED = {
  busy: () => t("A room location run is going: stop it first."),
  not_charging: () => t("Mapping needs the robot charging on its dock, so it never runs flat away from it: check that the dock has power and the robot sits on it."),
  battery_low_run: () => t("Mapping needs the robot at {n} % or more: let it charge on its dock first.", { n: RUN_MIN_BATTERY }),
  not_supported: () => t("This robot can't be sent to map from PadSpan: map the floor in its own app."),
};
/** The server's refusal of "names", where it differs from the card's own words (map_not_saved and segment_gone are
 *  robovac_works.js REFUSED_MORE's). */
export const NAME_REFUSED = { not_supported: () => t("This robot's rooms can't be renamed from PadSpan.") };

const why = (map, code) => (map[code] ? map[code]() : W && W.REFUSED_MORE[code] ? W.REFUSED_MORE[code]() : null);
// A refusal said in this step's words; anything else goes on to the card's own words.
const worded = (e, map) => { const w = e && why(map, e.code); return w ? new Error(w) : e; };

/**
 * The card's Set up section. kit: the card's {mk, button, doing, call, C, api, close}; s: the status, whose driver
 * block has the "setup" block ({map, map_count, mapping, stopped_away, can_map, names}); st: the card's state. Your
 * rooms on its floor (zone_rooms) come only with a read with the rooms, so they are kept from the last answer that
 * had them, in the field the card's presets keep them in (st.zoneRooms; robot_contracts.md §20). st.setupMem holds
 * the choices in the list while the card is drawn again. The rooms, and with them the card's map check
 * (st.mapCheck), are read again (st.rooms = null) when a mapping run ends, when its map turns saved (or is gone)
 * and when rooms were renamed; the naming list waits for that check, so a map that moved is never named through
 * the old line-up.
 */
export function setupPart(kit, s, st) {
  const { mk, button, doing, call, C } = kit;
  const su = (s.driver && s.driver.setup) || {};
  let mem = st.setupMem;
  if (!mem || mem.who !== st.who) mem = st.setupMem = { who: st.who, choice: {}, mapping: false, map: null, checked: false };
  if (Array.isArray(s.zone_rooms)) st.zoneRooms = s.zone_rooms;
  if (Array.isArray(s.segments)) st.segments = s.segments;
  // A mapping run just ended, or its map is saved now (or gone): the map it has may sit elsewhere, so its rooms and
  // the map check are read again before its rooms are named. While it maps, nothing is named.
  const changed = (mem.mapping && !su.mapping) || (mem.map && mem.map !== su.map);
  if (su.mapping) mem.checked = false;
  else if (changed) { st.rooms = null; mem.checked = false; }
  else if (st.rooms) mem.checked = true;
  mem.mapping = !!su.mapping;
  mem.map = su.map || null;

  const box = mk("div", null);
  box.setAttribute("data-robovac", "setup");
  box.appendChild(mk("div", C.h, t("Set up")));
  box.appendChild(mk("div", C.muted, t("After it is paired in its maker's app once, the rest is done here: map the floor, name its rooms from your floor plan, then set up cleaning presets.")));
  const step = (text) => box.appendChild(mk("div", "font-size:13px;font-weight:700;margin-top:10px", text));
  const line = (text, style) => box.appendChild(mk("div", style || "font-size:12px;margin-top:4px", text));
  const lineUp = (text) => box.appendChild(W && W.linked ? W.linked(kit, W.IMPORT_LINK, text) : mk("div", C.muted, text));

  // ── 1. Map this floor ──
  step(t("1. Map this floor"));
  const saved = su.map === "saved";
  if (su.mapping) {
    // While it maps: what it has covered so far, its battery and how long it has been at it.
    const m = su.mapping;
    const m2 = typeof m.area_m2 === "number" ? Math.round(m.area_m2) : null;
    const bat = typeof m.battery === "number" ? m.battery : s.state && typeof s.state.battery === "number" ? s.state.battery : null;
    const parts = [m2 !== null ? t("Mapping this floor: {m2} m² so far", { m2 }) : t("Mapping this floor")];
    if (bat !== null) parts.push(t("battery {n} %", { n: bat }));
    const min = typeof m.minutes === "number" ? Math.round(m.minutes) : null;
    if (min !== null) parts.push(tn(min, "{n} minute so far", "{n} minutes so far"));
    line(parts.join(" · "), "font-size:12px;font-weight:600;margin-top:4px");
    line(t("It saves its map once it is back on its dock by itself: leave it be until then."), C.muted);
  } else {
    line(saved ? "✓ " + t("The robot has saved its map.")
      : "✗ " + t("The robot has not saved a map yet: it saves one when a mapping run ends back on its dock by itself."));
    // Stopped away from its dock and not charging, its map not saved: said, with what to do (§15 step 3).
    if (su.stopped_away && !saved) line(t("The robot has stopped away from its dock and is not charging (its battery may have run out), so no map was saved. Put it back on its dock, let it charge, then map again."), C.warn);
    if (su.can_map === "not_supported") line(MAP_REFUSED.not_supported(), C.muted);
    else {
      // Over a saved map, mapping again can replace it (Tasshack's start_fast_mapping resets the map it shows): its
      // rooms' names and what was set on it in the maker's app, and its line-up with the floor.
      const ask = saved
        ? t("Map this floor again? The robot makes a new map, which can take the place of the one it has saved: its rooms' names and anything set on that map in its app (such as no-go zones) can be lost, and the new map must be lined up with your floor again before rooms are cleaned from PadSpan. It drives through every room it can reach, then goes back to its dock and saves its map there.")
        : t("Send the robot to map this floor? It drives through every room it can reach, then goes back to its dock and saves its map there. Open the doors of the rooms it should map.");
      const map = async () => {
        if (!confirm(ask)) return null;
        try { await call("robot_setup", { action: "map" }); } catch (e) { throw worded(e, MAP_REFUSED); }
        return true;
      };
      const row = mk("div", C.row);
      row.appendChild(button(saved || su.stopped_away ? t("Map again") : t("Map this floor"),
        doing(map, (r) => (r ? t("Mapping started: leave the robot be until it is back on its dock.") : null)), !saved, !!su.can_map));
      box.appendChild(row);
      // Why it can't go now, before anything is pressed (the leave-dock rule: charging on its dock, enough battery).
      if (su.can_map) line(why(MAP_REFUSED, su.can_map) || String(su.can_map), C.warn);
    }
  }

  // ── 2. Name the rooms from your floor plan ──
  step(t("2. Name the rooms from your floor plan"));
  const names = Array.isArray(su.names) ? su.names : [];
  if (!(s.link && s.link.map)) {
    // The room each of its rooms lies in comes from its map lined up on the floor: that comes first.
    lineUp(t("First line the robot's map up with your floor: Mapping → Layout → Import from a robot vacuum"));
  } else if (names.length && st.mapCheck) {
    // Its map no longer sits where it was lined up (or that can't be told): the rooms suggested through the old
    // line-up could be the wrong ones, and a name sent stays on the robot, so it is lined up again first.
    lineUp(t("The robot's map has moved since it was lined up with your floor (or PadSpan can't tell), so its rooms can't be matched to yours. Line it up again: Mapping → Layout → Import from a robot vacuum"));
  } else if (names.length && su.mapping) {
    line(t("Its rooms are named once it is back on its dock with its map saved."), C.muted);
  } else if (names.length && !mem.checked) {
    line(t("Checking the robot's map against your floor…"), C.muted);
  } else if (names.length) {
    const id = (g) => String(g.segment_id);
    const rooms = [];
    for (const r of [...(Array.isArray(st.zoneRooms) ? st.zoneRooms : []), ...names.map(g => g.room)]) if (r && !rooms.includes(r)) rooms.push(r);
    const chosen = (g) => (Object.prototype.hasOwnProperty.call(mem.choice, id(g)) ? mem.choice[id(g)] : g.room || "");
    line(t("Each of the robot's rooms gets the room of your floor plan it lies in. Check them, then name them on the robot."), C.muted);
    for (const g of names) {
      const row = mk("div", C.row);
      row.setAttribute("data-segment", id(g));
      row.appendChild(mk("span", "font-size:12px;min-width:110px", `${g.robot_name || id(g)} →`));
      const sel = mk("select", C.input);
      const keep = mk("option", null, t("(keep its name)"));
      keep.value = "";
      sel.appendChild(keep);
      for (const r of rooms) { const o = mk("option", null, r); o.value = r; sel.appendChild(o); }
      sel.value = chosen(g);
      sel.addEventListener("change", () => { mem.choice[id(g)] = sel.value; });
      row.appendChild(sel);
      box.appendChild(row);
    }
    const name = async () => {
      const send = names.map(g => ({ segment_id: id(g), name: chosen(g) })).filter((n, i) => n.name && n.name !== names[i].robot_name);
      if (!send.length) return { none: true };
      try { await call("robot_setup", { action: "names", names: send }); } catch (e) { throw worded(e, NAME_REFUSED); }
      mem.choice = {};
      st.rooms = null;   // the presets' read of the robot's rooms brings their new names
      return { named: send.length };
    };
    const row = mk("div", C.row);
    row.appendChild(button(t("Name them on the robot"), doing(name, (r) => (!r ? null : r.none ? t("Its rooms already have these names.")
      : tn(r.named, "Named {n} room on the robot", "Named {n} rooms on the robot"))), true));
    box.appendChild(row);
  } else if (s.presets && s.presets.can_rooms && Array.isArray(st.segments) && st.segments.length) {
    // Rooms of its own on a map it has not saved (one made again each run): its presets clean those, as the
    // presets below do; they are named here once its map is saved.
    line(t("The robot's map has rooms of its own, so presets clean those. They can be named here once it has saved its map."), C.muted);
  } else if (s.presets && s.presets.can_zones) {
    line(t("The robot's map has no rooms of its own yet, so its rooms come from your floor plan: presets clean each of them as a zone."), C.muted);
  } else {
    line(t("The robot's map has no rooms of its own yet, so only Full house can be offered."), C.muted);
  }

  // ── 3. Presets ──
  step(t("3. Cleaning presets"));
  line(t("Full house is always there; named groups of rooms are set up under Cleaning presets, below."), C.muted);
  return box;
}
