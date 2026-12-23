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
//                         Mapping again over a saved map is asked with what it can cost. A working map it has not
//                         saved (setup.working: the owner's P10, whose first mapping ran flat on an unpowered dock)
//                         is said as such: it has no rooms until it is saved, so Map this floor stays the step. Only
//                         a saved map, or rooms of its own (setup.has_rooms), makes Map this floor a second choice.
//   2. Line it up with   its SAVED map lined up with the floor from here (the owner, 2026-11-30: a new owner never
//      your floor        found Mapping, and a map linked before it was saved went wrong once it was saved in a new
//                         frame): waiting for its saved map; Line it up, linked at once when PadSpan is sure (Undo
//                         offered), else the fit drawn over your rooms with Link it; no rooms drawn yet: the floor
//                         made from its map. PadSpan's own mapping run is lined up with no press once its map is
//                         saved (driver.setup.lineup, robot_lineup.py). Mapping's import stays for doing it by hand.
//   3. Name the rooms     with its map lined up on the floor, and still lined up (the card's map check), each of the
//      from your plan     robot's own rooms is matched to the floor plan's by the floor they share (robot_names.py;
//                         the owner, 2026-11-29): the room it lies in; two rooms it covers, split along the plan's wall
//                         between them; two of its rooms in one of yours, merged or numbered; in none, its own name.
//                         Checked in a list, asked once, then done on the robot. A robot whose map is not saved is
//                         told naming needs its rooms, which come with its saved map; meanwhile its rooms come
//                         from the plan, cleaned as zones (§16).
//   4. Back up its map    its saved map backed up on the robot (after its rooms are named, and Back up now)
//   5. Beacon readings    where the Beacon improvement program can run on it (status beacon.can): its switch and
//                         what it costs
//   6. Presets            the cleaning presets on this card, made of those rooms
//
// Each step is shown done (✓), next (→) or waiting, and the next one is named first, so the one next thing is plain.
// Drawn only where the status's driver block has a "setup" block (robot_dreame.DreameDriver.map_state; the WP5
// note of robot_contracts.md, §25), on the card an administrator opens, never on a wall (the card draws only the
// robot's state there). Calls only the robot_setup command (ws_robot_setup.py: map, lineup, link, make_floor, undo,
// names, backup, restore) and the program's switch (robot_beacon_set). Its words are group robot.
//
// Step 1 also keeps the saved map (the owner, 2026-11-30: one saved map per floor, made once): the robot showing
// another map: its saved map restored from its copy first, lining a new one up again second; Map again over it asked
// with its backup and that PadSpan lines the new map up from its dock while it maps.
//
// A robot running Valetudo at its address (brief 2026-12-05 item 2) has its own, shorter Set up (restSetupPart), from
// the status's top-level setup block (robot_valetudo_names.setup_block; its status has no driver block): its map lined
// up with your floor (Mapping's import), then its rooms named from your floor plan with the same list, split and
// joined only where its Valetudo can (setup.can), with how to undo said first, since Valetudo keeps no backup of its map.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
// The step link to Mapping → Layout → Import from a robot vacuum, and the robot's other words.
const W = await import(`./robovac_works.js${_shared}`)
  .catch(() => import(`./robovac_works.js${new URL(import.meta.url).search}`)).catch(() => null);
// The line-up's drawing (the robot's floor over your rooms), as Mapping's fit and the card's map draw it.
const L = await import(`./robovac_link.js${_shared}`)
  .catch(() => import(`./robovac_link.js${new URL(import.meta.url).search}`)).catch(() => null);

// vacuum_run.RUN_MIN_BATTERY: the battery a robot leaves its dock with, to map as for a run (robovac_works.js says
// the same 40 for a run).
const RUN_MIN_BATTERY = 40;

/** Why the robot can't be sent to map now (setup.can_map, or the server's refusal of "map"), in a mapping's words:
 *  the leave-dock rule a room location run keeps (vacuum_run.RobotDriver.leave_dock_refusal), said for mapping. */
export const MAP_REFUSED = {
  busy: () => t("A room location run is going: stop it first."),
  not_charging: () => t("Mapping needs the robovac charging on its dock, so it never runs flat away from it: check that the dock has power and the robovac sits on it."),
  battery_low_run: () => t("Mapping needs the robovac at {n} % or more: let it charge on its dock first.", { n: RUN_MIN_BATTERY }),
  not_supported: () => t("This robovac can't be sent to map from PadSpan: map the floor in its own app."),
};
/** The server's refusal of "names", where it differs from the card's own words (map_not_saved, segment_gone,
 *  rooms_changed and map_edit_unseen are robovac_works.js REFUSED_MORE's). */
export const NAME_REFUSED = { not_supported: () => t("This robovac's rooms can't be renamed from PadSpan.") };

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
  box.appendChild(mk("div", C.muted, t("After it is paired in its maker's app once, the rest is done here: map the floor, line its map up with your floor, name its rooms from your floor plan, then set up cleaning presets.")));
  const line = (text, style) => box.appendChild(mk("div", style || "font-size:12px;margin-top:4px", text));
  const lineUp = (text) => box.appendChild(W && W.linked ? W.linked(kit, W.IMPORT_LINK, text) : mk("div", C.muted, text));

  // The steps in order, each done (✓), the next one (→) or waiting, so the one next thing is always plain.
  const saved = su.map === "saved";
  // Done with this step: a saved map, or rooms of its own. A working map it hasn't saved is not (no rooms on it yet).
  const complete = saved || su.has_rooms === true;
  const lu = su.lineup && typeof su.lineup === "object" ? su.lineup : null;
  const names = Array.isArray(su.names) ? su.names : [];
  const lined = lu ? lu.state === "linked" : !!(s.link && s.link.map);
  const differs = su.map_differs === true || st.mapCheck === "map_changed";
  const bk = s.beacon && s.beacon.can === true ? s.beacon : null;
  const steps = [["map", complete], ["lineup", saved && lined && !differs], ["names", saved && lined && named(names)],
    ["backup", !!(su.backup && su.backup.at) && !differs], ...(bk ? [["beacon", bk.on === true]] : [])];
  const nextKey = (steps.find(([, done]) => !done) || [null])[0];
  const titles = { map: t("Map this floor"), lineup: t("Line it up with your floor"), names: t("Name the rooms from your floor plan"),
    backup: t("Back up its map"), beacon: t("Beacon readings") };
  line(nextKey ? t("Next: {step}", { step: titles[nextKey] }) : "✓ " + t("Set up is done."), "font-size:12px;font-weight:600;margin-top:6px");
  let n = 0;
  const step = (key) => {
    n += 1;
    const done = (steps.find(([k]) => k === key) || [])[1];
    const text = key === "map" ? t("1. Map this floor") : key === "presets" ? t("{n}. Cleaning presets", { n }) : `${n}. ${titles[key]}`;
    const head = mk("div", `font-size:13px;font-weight:700;margin-top:10px${done || key === nextKey || key === "presets" ? "" : ";opacity:0.6"}`,
      (done ? "✓ " : key === nextKey ? "→ " : "") + text);
    head.setAttribute("data-step", key);
    box.appendChild(head);
  };

  // ── 1. Map this floor ──
  step("map");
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
    line(saved ? "✓ " + t("The robovac has saved its map.")
      : su.working && !complete ? "✗ " + t("The robovac has a working map but hasn't saved it, so it has no rooms of its own yet. Map this floor saves the map and divides it into rooms; then step 3 gives them your room names.")
      : "✗ " + t("The robovac has not saved a map yet: it saves one when a mapping run ends back on its dock by itself."));
    // Stopped away from its dock and not charging, its map not saved: said, with what to do (§15 step 3).
    if (su.stopped_away && !saved) line(t("The robovac has stopped away from its dock and is not charging (its battery may have run out), so no map was saved. Put it back on its dock, let it charge, then map again."), C.warn);
    const linked = mapKept(kit, box, line, lineUp, s, su, st, saved);
    if (su.can_map === "not_supported") line(MAP_REFUSED.not_supported(), C.muted);
    else {
      // Over a saved map, mapping again can replace it (Tasshack's start_fast_mapping resets the map it shows): its
      // rooms' names and what was set on it in the maker's app, and its line-up with the floor. Over the saved map
      // lined up with this floor: its backup, and that PadSpan lines the new one up from its dock while it maps.
      const bkAt = su.backup && su.backup.at ? when(su.backup.at) : null;
      const ask = saved
        ? t("Map this floor again? The robovac makes a new map, which can take the place of the one it has saved: its rooms' names and anything set on that map in its app (such as no-go zones) can be lost, and the new map must be lined up with your floor again before rooms are cleaned from PadSpan. It drives through every room it can reach, then goes back to its dock and saves its map there.")
          + (linked ? "\n\n" + (bkAt ? t("Its saved map is backed up on the robovac ({date}) and can be restored from this card.", { date: bkAt })
            : t("Its saved map is not backed up yet: back it up first, so it can be restored from this card."))
            + " " + t("While it maps, PadSpan lines the new map up from its dock and keeps your rooms.") : "")
        : t("Send the robovac to map this floor? It drives through every room it can reach, then goes back to its dock and saves its map there. Open the doors of the rooms it should map.");
      const map = async () => {
        if (!confirm(ask)) return null;
        try { await call("robot_setup", { action: "map" }); } catch (e) { throw worded(e, MAP_REFUSED); }
        return true;
      };
      // The Beacon improvement program on: the mapping run takes its 90 s readings too (the owner, 2026-11-30).
      if (s.beacon && s.beacon.on === true) line(t("The Beacon improvement program is on, so the robovac can also stop for 90 s at a spot or two while it maps, for its beacon readings: at most 30 % added to the run."), C.muted);
      const row = mk("div", C.row);
      row.appendChild(button(complete || su.stopped_away ? t("Map again") : t("Map this floor"),
        doing(map, (r) => (r ? t("Mapping started: leave the robovac be until it is back on its dock.") : null)), !complete, !!su.can_map));
      box.appendChild(row);
      // Why it can't go now, before anything is pressed (the leave-dock rule: charging on its dock, enough battery).
      if (su.can_map) line(why(MAP_REFUSED, su.can_map) || String(su.can_map), C.warn);
    }
  }

  // ── 2. Line it up with your floor ──
  step("lineup");
  lineupPart(kit, box, line, lineUp, s, su, st, lu, saved, differs);

  // ── 3. Name the rooms from your floor plan ──
  step("names");
  // Why naming can't be done yet: the robot's own rooms come only with a saved map (step 1).
  const waits = su.has_rooms === false && !saved && !names.length && !su.mapping;
  if (waits) line(t("Naming isn't available yet: the robovac has no rooms of its own until it has saved its map (step 1)."), C.muted);
  if (lu ? saved && !lined : !(s.link && s.link.map)) {
    // The room each of its rooms lies in comes from its map lined up on the floor: that comes first.
    if (lu) line(t("Its rooms are named once its saved map is lined up with your floor (step 2)."), C.muted);
    else lineUp(t("First line the robovac's map up with your floor: Mapping → Layout → Import from a robovac"));
  } else if (saved && st.mapCheck) {
    // Its map no longer sits where it was lined up (or that can't be told): the rooms suggested through the old
    // line-up could be the wrong ones, and a name sent stays on the robot, so it is lined up again first.
    lineUp(t("The robovac's map has moved since it was lined up with your floor (or PadSpan can't tell), so its rooms can't be matched to yours. Line it up again: Mapping → Layout → Import from a robovac"));
  } else if (saved && su.mapping) {
    line(t("Its rooms are named once it is back on its dock with its map saved."), C.muted);
  } else if (saved && !mem.checked) {
    line(t("Checking the robovac's map against your floor…"), C.muted);
  } else if (saved && !names.length) {
    // Saved, checked, and still none matched: its map camera could not be read for its rooms' floor.
    line(t("PadSpan couldn't read the robovac's rooms from its map camera: open its card again in a minute."), C.warn);
  } else if (saved) {
    namesPart(kit, box, line, names, su, mem, st);
  } else {
    // Its map not saved (the owner's P10 today: no rooms at all): naming waits for its map; its presets meanwhile.
    if (!waits) line(t("Name rooms needs the robovac's rooms; it gets them when it saves its map."), C.muted);
    if (s.presets && s.presets.can_rooms && Array.isArray(st.segments) && st.segments.length) {
      // Rooms of its own on a map it has not saved (one made again each run): its presets clean those, as the
      // presets below do; they are named here once its map is saved.
      line(t("The robovac's map has rooms of its own, so presets clean those. They can be named here once it has saved its map."), C.muted);
    } else if (s.presets && s.presets.can_zones) {
      line(t("The robovac's map has no rooms of its own yet, so its rooms come from your floor plan: presets clean each of them as a zone."), C.muted);
    } else {
      line(t("The robovac's map has no rooms of its own yet, so only Full house can be offered."), C.muted);
    }
  }

  // ── 4. Back up its map ──
  step("backup");
  backupPart(kit, box, line, su, saved && lined && !differs ? su.linked_map : null);

  // ── 5. Beacon readings, where the program can run on this robot ──
  if (bk) {
    step("beacon");
    line(t("On each clean PadSpan starts, the robovac can stop for 90 s at a new spot so PadSpan can check where it places the tag riding on it: at most 30 % added to a clean."), C.muted);
    const row = mk("div", C.row);
    const sw = button(bk.on ? t("Turn off") : t("Turn on"), doing(() => call("robot_beacon_set", { on: !bk.on })), !bk.on);
    sw.setAttribute("data-robovac", "setup-beacon");
    row.append(sw, mk("span", "font-size:12px;font-weight:600", bk.on ? t("On") : t("Off")));
    box.appendChild(row);
  }

  // ── Presets ──
  step("presets");
  line(t("Full house is always there; named groups of rooms are set up under Cleaning presets, below."), C.muted);
  return box;
}

/** How to undo PadSpan's changes on a robot running Valetudo, which keeps no backup of its map (brief 2026-12-05
 *  item 2: said before the confirm, never a backup promised). edits: it can split and join rooms too. */
const valetudoUndo = (edits) => t("Valetudo keeps no backup of the robovac's map.") + " " + (edits
  ? t("To undo a split, join the two rooms again in Valetudo; to undo a join, split the room there again. A name can be changed back there too.")
  : t("A name can be changed back in Valetudo."));

/**
 * The Set up of a robot running Valetudo at its address (s.setup: robot_valetudo_names.setup_block, there only while
 * its Valetudo can rename rooms; {can: {split, join, rename}, names, names_from}). Its map lined up with your floor
 * (Mapping's import, s.link.valetudo, still where it was: the card's map check), then its rooms named from your floor
 * plan with namesPart's list (robot_setup names), split and joined only where it can, and how to undo said first; then
 * the presets. Its rooms come only with a read with the rooms, so the last ones are kept (st.setupNames) and read
 * again when the card reads its rooms again (st.rooms = null, as after naming them).
 */
export function restSetupPart(kit, s, st) {
  const { mk, C } = kit;
  const su = s.setup || {};
  const can = su.can || {};
  let mem = st.setupMem;
  if (!mem || mem.who !== st.who) mem = st.setupMem = { who: st.who, choice: {}, mapping: false, map: null, checked: false };
  if (Array.isArray(su.names)) st.setupNames = su.names;
  // A block that came before its rooms did (its capabilities read since): its rooms are read again, with the list.
  else if (st.rooms && !Array.isArray(st.setupNames)) st.rooms = null;
  const box = mk("div", null);
  box.setAttribute("data-robovac", "setup");
  box.appendChild(mk("div", C.h, t("Set up")));
  const line = (text, style) => box.appendChild(mk("div", style || "font-size:12px;margin-top:4px", text));
  const lineUp = (text) => box.appendChild(W && W.linked ? W.linked(kit, W.IMPORT_LINK, text) : mk("div", C.muted, text));
  const lined = !!(s.link && s.link.valetudo) && !st.mapCheck;
  const names = st.rooms && Array.isArray(st.setupNames) ? st.setupNames : null;
  const steps = [["lineup", lined], ["names", lined && !!names && named(names, can)]];
  const nextKey = (steps.find(([, done]) => !done) || [null])[0];
  const titles = { lineup: t("Line it up with your floor"), names: t("Name the rooms from your floor plan") };
  line(nextKey ? t("Next: {step}", { step: titles[nextKey] }) : "✓ " + t("Set up is done."), "font-size:12px;font-weight:600;margin-top:6px");
  let n = 0;
  const step = (key) => {
    n += 1;
    const done = (steps.find(([k]) => k === key) || [])[1];
    const head = mk("div", `font-size:13px;font-weight:700;margin-top:10px${done || key === nextKey || key === "presets" ? "" : ";opacity:0.6"}`,
      (done ? "✓ " : key === nextKey ? "→ " : "") + (key === "presets" ? t("{n}. Cleaning presets", { n }) : `${n}. ${titles[key]}`));
    head.setAttribute("data-step", key);
    box.appendChild(head);
  };

  // ── 1. Line it up with your floor: Mapping's import from its address ──
  step("lineup");
  if (lined) line("✓ " + t("The robovac's map is lined up with this floor."));
  else if (s.link && s.link.valetudo && st.mapCheck) lineUp(t("The robovac's map has moved since it was lined up with your floor (or PadSpan can't tell), so its rooms can't be matched to yours. Line it up again: Mapping → Layout → Import from a robovac"));
  else lineUp(t("First line the robovac's map up with your floor: Mapping → Layout → Import from a robovac"));

  // ── 2. Name the rooms from your floor plan ──
  step("names");
  if (!lined) line(t("Its rooms are named once its map is lined up with your floor (step 1)."), C.muted);
  else if (!names) line(t("Checking the robovac's map against your floor…"), C.muted);
  else if (!names.length) line(t("The robovac's map has no rooms of its own yet, so there is nothing to name: let it finish mapping in Valetudo."), C.muted);
  else namesPart(kit, box, line, names, su, mem, st, { can, undo: valetudoUndo(!!(can.split || can.join)) });

  // ── Presets ──
  step("presets");
  line(t("Full house is always there; named groups of rooms are set up under Cleaning presets, below."), C.muted);
  return box;
}

/** Its rooms already have the names step 3 would give them (namesPart's own rule, nothing split or merged). can: what
 *  the robot can change ({split}; a robot that can't split a room keeps it whole, named after its larger part). */
function named(names, can) {
  if (!names.length) return false;
  return names.every((g) => {
    if (g.case === "split" && g.wall && (!can || can.split)) return false;
    const grp = g.case === "several" && Array.isArray(g.group) && g.group.length > 1 ? g.group : null;
    if (grp) return numbered(g.room, grp.length)[grp.indexOf(String(g.segment_id))] === g.robot_name;
    return !g.room || g.room === g.robot_name;
  });
}

/** A date as the server keeps it ("2026-11-30 17:55", or ISO), to the minute. */
const when = (d) => String(d).replace("T", " ").slice(0, 16);

/** The line-up's refusals in its own words (robot_lineup.py); the rest are the robot's (robovac_works.js). */
export const LINEUP_REFUSED = {
  map_not_saved: () => t("The robovac has no saved map yet: let a mapping run end on its dock, then line it up."),
  no_fit: () => t("Line the robovac's map up again: the fit shown has gone."),
  robot_busy: () => t("The robovac is mapping, cleaning or finishing a clean: line it up once it is back on its dock."),
};

/** Why a line-up was shown for a press rather than linked (robot_lineup.verdict's words). */
const NOT_SURE = {
  weak: () => t("PadSpan isn't sure enough of this fit to link it by itself: check it against your rooms."),
  unclear: () => t("Another floor fits nearly as well, so PadSpan didn't link it by itself: check that it is the right floor."),
  far: () => t("It doesn't agree with where the robovac's link put its dock before, so PadSpan didn't link it by itself: check it."),
  floor_empty: () => t("Some of your floors have no rooms drawn yet, so PadSpan can't be sure this is the robovac's floor: check it."),
};

/**
 * Step 2 (driver.setup.lineup, robot_lineup.status_of; the owner, 2026-11-30): the robot's saved map lined up with
 * the floor from here. Waiting for its saved map (a map made again every run is never lined up); "Line it up", which
 * links at once when PadSpan is sure (robot_setup lineup) and says so with Undo (robot_setup undo); a fit it is not
 * sure of, drawn over your rooms with where each of its rooms lands, and Link it (robot_setup link); no rooms drawn
 * yet: the floor made from its map (robot_setup make_floor). Mapping's import stays for lining it up by hand. A
 * line-up PadSpan made from its dock while it mapped (setup.anchored) is said with the way to a closer fit.
 */
function lineupPart(kit, box, line, lineUp, s, su, st, lu, saved, differs) {
  const { mk, button, doing, call, C } = kit;
  const map = !!(s.link && s.link.map);
  if (su.anchored && map) {
    const n = Math.round(Math.abs(Number(su.anchored.turn_deg) || 0));
    lineUp(t("PadSpan lined the robovac's new map up from its dock while it mapped (turned {n}°). Check it in Mapping → Re-fit for a closer fit.", { n }));
  }
  const send = (action, ok, more) => doing(async () => {
    let r;
    try { r = await call("robot_setup", { action, ...(more ? more() : {}) }); } catch (e) { throw worded(e, LINEUP_REFUSED); }
    st.rooms = null;   // its rooms and the card's map check are read again, through the new link
    return r || true;
  }, ok);
  if (!lu) {
    if (map) line("✓ " + t("The robovac's saved map is lined up with this floor."), C.muted);
    return;
  }
  if (su.mapping) { line(t("It is lined up with your floor once its map is saved on its dock."), C.muted); return; }
  if (lu.state === "wait_saved") {
    line(su.can_map === "not_supported"
      ? t("This waits for the robovac's saved map: map the floor in its own app, then line it up here.")
      : t("This waits for the robovac's saved map (step 1). A map it hasn't saved is made again on every run, in a new place, so PadSpan never lines one up."), C.muted);
  } else if (lu.state === "needed") {
    line(t("PadSpan lines the robovac's saved map up with your floor's rooms. When it is sure, it links it at once and you can undo it here; otherwise it shows you the fit to check."), C.muted);
    const said = (r) => {
      const d = r && r.done;
      if (!d) return null;
      if (d.done === "linked") return t("Lined up with your floor and linked. Undo it here if it isn't right.");
      if (d.done === "suggested" && d.why === "no_fit") return t("PadSpan found no clear place for the robovac's map on your floors: line it up by hand in Mapping → Layout.");
      if (d.done === "suggested") return t("Check the line-up PadSpan suggests, then link it.");
      return null;
    };
    const row = mk("div", C.row);
    row.appendChild(button(lu.relink ? t("Line it up again") : t("Line it up with your floor"), send("lineup", said), !differs));
    box.appendChild(row);
    lineUp(t("Or line it up by hand: Mapping → Layout → Import from a robovac"));
  } else if (lu.state === "suggested") {
    suggestionPart(kit, box, line, lineUp, lu.suggestion || {}, send);
  } else if (lu.state === "make_floor") {
    // Its floor: the one Home Assistant floor with no plan and no room, else the one picked here (kept while the card
    // is drawn again).
    const floors = Array.isArray(lu.floors) ? lu.floors : [];
    const mem = st.setupMem || {};
    if (floors.length === 1) mem.floor = floors[0].id;
    else if (!floors.some(f => f.id === mem.floor)) mem.floor = "";
    line(t("Your house has no rooms drawn yet. PadSpan can make this floor from the robovac's saved map, its rooms with it."), C.muted);
    const make = send("make_floor", (r) => (r ? t("This floor is made from the robovac's map, and the robovac is linked to it.") : null),
      () => ({ floor_id: mem.floor }));
    const ask = async () => (mem.floor && confirm(t("Make this floor from the robovac's saved map? Its picture becomes the floor's plan and its rooms become your rooms (rectangles, to adjust in Mapping), and the robovac is linked to it.")) ? make() : null);
    const row = mk("div", C.row);
    const go = button(t("Make this floor from the robovac's map"), ask, true, !mem.floor);
    if (floors.length > 1) {
      const sel = mk("select", C.input);
      sel.setAttribute("data-robovac", "setup-floor");
      for (const [v, label] of [["", t("Which floor is it?")], ...floors.map(f => [f.id, f.name || f.id])]) {
        const o = mk("option", null, label); o.value = v; sel.appendChild(o);
      }
      sel.value = mem.floor;
      sel.addEventListener("change", () => { mem.floor = sel.value; go.disabled = !sel.value; go.style.opacity = sel.value ? "" : "0.45"; });
      row.appendChild(sel);
    }
    row.appendChild(go);
    box.appendChild(row);
  } else if (lu.state === "no_rooms") {
    lineUp(t("Draw your rooms first, then line the robovac's map up here: Mapping → Layout"));
  } else if (lu.state === "linked") {
    const lm = saved && map ? su.linked_map : null;
    line("✓ " + (lm && lm.name ? t("{name} is the robovac's saved map, lined up with this floor.", { name: lm.name })
      : t("The robovac's saved map is lined up with this floor.")));
    if (lu.auto) {
      line(t("PadSpan lined it up by itself (score {score} %).", { score: Math.round((Number(lu.auto.score) || 0) * 100) }), C.muted);
      const undo = send("undo", (r) => (r ? t("Line-up undone.") : null));
      const ask = async () => (confirm(t("Undo the line-up PadSpan made by itself? The robovac's link goes back to what it was before (none, if this was its first). Your rooms stay as they are.")) ? undo() : null);
      const row = mk("div", C.row);
      row.appendChild(button(t("Undo"), ask, false));
      box.appendChild(row);
    }
  }
}

/** A line-up PadSpan isn't sure of: why, how well it fits, the robot's floor drawn over your rooms (robovac_link.js's
 *  drawing, where it loads), where each of its rooms lands, then Link it, or Mapping's import to adjust it by hand. */
function suggestionPart(kit, box, line, lineUp, g, send) {
  const { mk, button, C } = kit;
  const pct = (v) => Math.round((Number(v) || 0) * 100);
  line((NOT_SURE[g.why] || NOT_SURE.weak)(), C.warn);
  line(t("Suggested fit: score {score} %, with {inside} % of the floor it reached inside your rooms.", { score: pct(g.score), inside: pct(g.inside) }), C.muted);
  if (L) {
    const rooms = L.roomShapes(g.rooms, g.floor_id);
    const outline = (Array.isArray(g.outline_m) ? g.outline_m : []).filter(p => Array.isArray(p) && p.length >= 2 && p.every(Number.isFinite));
    const dock = Array.isArray(g.dock_m) && g.dock_m.every(Number.isFinite) ? g.dock_m : null;
    const vb = L.viewBox(rooms, null, null, dock ? [...outline, dock] : outline);
    const wrap = mk("div", "width:100%;height:220px;margin-top:6px;border-radius:6px;background:#0a140e");
    wrap.setAttribute("data-robovac", "lineup-map");
    wrap.setAttribute("role", "img");
    wrap.setAttribute("aria-label", t("The robovac's map over this floor's rooms"));
    wrap.innerHTML = L.houseSvg(rooms, vb, (u) => (outline.length >= 3
      ? `<polygon points="${outline.map(p => `${L.q(p[0])},${L.q(p[1])}`).join(" ")}" fill="rgba(94,234,212,0.18)" stroke="#5eead4" stroke-width="${L.q(u * 0.3)}"/>` : "")
      + (dock ? `<circle cx="${L.q(dock[0])}" cy="${L.q(dock[1])}" r="${L.q(u * 1.2)}" fill="#fbbf24" stroke="#0a140e" stroke-width="${L.q(u * 0.3)}"/>` : ""));
    box.appendChild(wrap);
  }
  for (const m of Array.isArray(g.matches) ? g.matches : []) {
    line(t("{robot} → {room}", { robot: m.robot_name || "?", room: m.room || t("(between rooms)") }));
  }
  const row = mk("div", C.row);
  row.appendChild(button(t("Link it"), send("link", (r) => (r ? t("Linked: the robovac's map is lined up with this floor. Your rooms were kept.") : null)), true));
  box.appendChild(row);
  lineUp(t("Or adjust it by hand: Mapping → Layout → Import from a robovac"));
}

/** Step 4: its saved map backed up on the robot (robot_dreame.DreameDriver.backup_map; the server backs it up after
 *  its rooms are named), when, and Back up now (robot_setup backup). lm: the saved map lined up, else null. */
function backupPart(kit, box, line, su, lm) {
  const { mk, button, doing, call, C } = kit;
  if (!lm) {
    line(t("Once its rooms are named, PadSpan backs its saved map up on the robovac, so it can be restored from this card."), C.muted);
    return;
  }
  const bk = su.backup && su.backup.at ? when(su.backup.at) : null;
  line(bk ? t("Backed up on the robovac: {date}", { date: bk }) : t("Not backed up yet"), C.muted);
  const backup = async () => {
    try { await call("robot_setup", { action: "backup" }); } catch (e) { throw worded(e, MAP_REFUSED); }
    return true;
  };
  const row = mk("div", C.row);
  row.appendChild(button(t("Back up now"), doing(backup, (r) => (r ? t("Backed up on the robovac.") : null)), false));
  box.appendChild(row);
}

/**
 * Step 1's saved map as the link keeps it (robot_dreame.DreameDriver.map_state; the owner, 2026-11-30: one saved map
 * per floor, backed up on the robot, restored first). The robot showing another map (setup.map_differs, or the card's
 * map check saying it moved): said, then its saved map restored from its newest copy (asked first, robot_setup
 * restore), and only then lining a new map up again. Its line-up is step 2's, its backup step 4's. Returns whether a
 * saved map is lined up with this floor.
 */
function mapKept(kit, box, line, lineUp, s, su, st, saved) {
  const { mk, button, doing, call, C } = kit;
  const map = !!(s.link && s.link.map);
  const lm = saved && map ? su.linked_map : null;
  if (!lm) return false;
  const name = lm.name || t("its saved map");
  const differs = su.map_differs === true || st.mapCheck === "map_changed";
  if (differs) {
    line(t("The robovac shows a different map from the one lined up with this floor, or its map has moved. Restore the lined-up map from its copy first; line the new map up again only if that can't be done."), C.warn);
    const copy = Array.isArray(su.recovery) && su.recovery.length ? su.recovery[0] : null;
    if (copy) {
      const date = copy.date ? when(copy.date) : "…";
      const restore = async () => {
        if (!confirm(t("Restore {name} on the robovac from its copy of {date}? The map it shows now is replaced by that copy. Leave the robovac on its dock until it has done so.", { name, date }))) return null;
        try { await call("robot_setup", { action: "restore", index: copy.index }); } catch (e) { throw worded(e, MAP_REFUSED); }
        st.rooms = null;   // its map and the card's map check are read again
        return true;
      };
      const row = mk("div", C.row);
      row.appendChild(button(t("Restore {name} from its copy of {date}", { name, date }),
        doing(restore, (r) => (r ? t("Restoring the map on the robovac: the card shows it once the robovac has.") : null)), true));
      box.appendChild(row);
    } else {
      line(t("The robovac holds no copy of the map lined up with this floor, so it can't be restored from here."), C.muted);
    }
    lineUp(t("Or line the robovac's map up with your floor again: Mapping → Layout → Import from a robovac"));
  }
  return true;
}

/** "Kitchen", "Kitchen 2", …: a PadSpan room's name for each of the robot's rooms in it, largest first. */
const numbered = (room, n) => Array.from({ length: n }, (_, i) => (i ? `${room} ${i + 1}` : room));
const listed = (xs) => (xs.length < 2 ? xs.join("") : t("{list} and {last}", { list: xs.slice(0, -1).join(", "), last: xs[xs.length - 1] }));

/**
 * Step 2's list (driver.setup.names: each of the robot's rooms matched to yours by the floor they share,
 * robot_names.py): one of your rooms, its name offered; two of yours, split along your wall between them (or, with no
 * wall, the larger's name); with others in one of yours, numbered ("Kitchen", "Kitchen 2") or, by choice, merged into one; in none
 * of yours, its own name kept. The choices live in mem (split, how, choice) while the card is drawn again; one
 * question says all of it before anything is sent (robot_setup names, with splits and merges). opt (a robot running
 * Valetudo at its address): {can: {split, join}} what its Valetudo can do, only those offered; undo: how to undo what
 * is sent, since no backup is made: said before the button, and in the question with a split or a merge.
 */
function namesPart(kit, box, line, names, su, mem, st, opt) {
  const { mk, button, doing, call, C } = kit;
  const can = { split: true, join: true, ...(opt && opt.can) };
  const undo = (opt && opt.undo) || null;
  const id = (g) => String(g.segment_id);
  const byId = new Map(names.map(g => [id(g), g]));
  const nameOf = (k) => (byId.get(k) ? byId.get(k).robot_name || k : k);
  const rooms = [];
  for (const r of [...(Array.isArray(st.zoneRooms) ? st.zoneRooms : []), ...names.map(g => g.room)]) if (r && !rooms.includes(r)) rooms.push(r);
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  mem.split = mem.split || {};
  mem.how = mem.how || {};
  const chosen = (g) => (has(mem.choice, id(g)) ? mem.choice[id(g)] : g.room || "");
  const splitting = (g) => can.split && g.case === "split" && !!g.wall && (has(mem.split, id(g)) ? mem.split[id(g)] : true);
  const group = (g) => (g.case === "several" && Array.isArray(g.group) && g.group.length > 1 ? g.group : null);
  // Numbered unless merged by choice (the owner's rule: rooms are kept separate).
  const how = (g) => { const k = group(g).join(","); return has(mem.how, k) ? mem.how[k] : "number"; };
  const pick = (options, value, onChange) => {
    const sel = mk("select", C.input);
    for (const [v, label] of options) { const o = mk("option", null, label); o.value = v; sel.appendChild(o); }
    sel.value = value;
    sel.addEventListener("change", () => onChange(sel.value));
    return sel;
  };
  line(t("Each of the robovac's rooms gets the room of your floor plan it lies in. Check them, then name them on the robovac."), C.muted);
  const drawn = new Set();
  for (const g of names) {
    const grp = group(g);
    if (grp) {
      // Two or more of its rooms in one of yours: one row for them all.
      const k = grp.join(",");
      if (drawn.has(k)) continue;
      drawn.add(k);
      const row = mk("div", C.row);
      row.setAttribute("data-group", k);
      row.appendChild(mk("span", "font-size:12px;min-width:110px", t("{rooms} are all in your {room}:", { rooms: listed(grp.map(nameOf)), room: g.room })));
      const opts = [["number", t("Name them {names}", { names: listed(numbered(g.room, grp.length)) })]];
      if (g.merge && can.join) opts.push(["merge", t("Merge them into one {room}", { room: g.room })]);
      row.appendChild(pick(opts, how(g), (v) => { mem.how[k] = v; }));
      box.appendChild(row);
      if (!g.merge && can.join) line(t("They don't touch on the robovac's map, so it can't merge them."), C.muted);
      continue;
    }
    const row = mk("div", C.row);
    row.setAttribute("data-segment", id(g));
    row.appendChild(mk("span", "font-size:12px;min-width:110px", `${g.robot_name || id(g)} →`));
    const sel = pick([["", t("(keep its name)")], ...rooms.map(r => [r, r])], chosen(g), (v) => { mem.choice[id(g)] = v; });
    if (g.case === "split" && g.wall && can.split) {
      // One of its rooms over two of yours: split along your wall between them, then each part named.
      const [a, b] = g.rooms;
      row.appendChild(pick([["split", t("Split it along your wall into {a} and {b}", { a, b })], ["one", t("Keep it one room")]],
        splitting(g) ? "split" : "one", (v) => { mem.split[id(g)] = v === "split"; sel.disabled = v === "split"; }));
      sel.disabled = splitting(g);
      row.appendChild(sel);
      box.appendChild(row);
      line(t("{a} and {b} are one room on the robovac.", { a, b }), C.muted);
      continue;
    }
    row.appendChild(sel);
    box.appendChild(row);
    if (g.case === "split" && g.wall) line(t("It covers {rooms}, and this robovac can't split rooms from PadSpan, so it gets the larger one's name.", { rooms: listed(g.rooms) }), C.muted);
    else if (g.case === "split") line(t("It covers {rooms}, and your floor plan has no wall between them to split it along, so it gets the larger one's name.", { rooms: listed(g.rooms) }), C.muted);
    else if (g.case === "none") line(t("It lies in none of your rooms, so it keeps its own name unless you pick one."), C.muted);
  }
  // Matched by its rooms' boxes (its live map): said, with the way to an exact match.
  if (su.names_from === "boxes") line(t("PadSpan matched the robovac's rooms by their outer edges only. For an exact match, turn on its \"Map data\" camera in Home Assistant."), C.muted);
  // No backup to restore (Valetudo keeps none): how to undo, before anything is pressed.
  if (undo) line(undo, C.muted);

  const name = async () => {
    const send = [], splits = [], merges = [], ask = [];
    let parts = 0;
    for (const g of names) {
      const grp = group(g);
      if (splitting(g)) {
        splits.push(id(g)); parts += 2;
        ask.push(t("{a} and {b} are one room on the robovac: split it along your wall?", { a: g.rooms[0], b: g.rooms[1] }));
      } else if (grp && how(g) === "merge") {
        if (grp[0] !== id(g)) continue;
        merges.push(grp.slice()); parts += 1;
        ask.push(t("{rooms} are all your {room} on the robovac: merge them into one?", { rooms: listed(grp.map(nameOf)), room: g.room }));
      } else {
        const want = grp ? numbered(g.room, grp.length)[grp.indexOf(id(g))] : chosen(g);
        if (want && want !== g.robot_name) send.push({ segment_id: id(g), name: want });
      }
    }
    if (!send.length && !splits.length && !merges.length) return { none: true };
    const n = send.length + parts;
    ask.push(tn(n, "Then name {n} room on the robovac.", "Then name {n} rooms on the robovac."));
    if (splits.length || merges.length) ask.push(t("Its cleaning presets made of these rooms may need setting up again."));
    if (undo && (splits.length || merges.length)) ask.push(undo);
    if (!confirm(ask.join("\n\n"))) return null;
    const msg = { action: "names", names: send };
    if (splits.length) msg.splits = splits;
    if (merges.length) msg.merges = merges;
    try { await call("robot_setup", msg); } catch (e) { throw worded(e, NAME_REFUSED); }
    mem.choice = {}; mem.split = {}; mem.how = {};
    st.rooms = null;   // the presets' read of the robot's rooms brings their new names, and the match again
    return { named: n };
  };
  const row = mk("div", C.row);
  row.appendChild(button(t("Name them on the robovac"), doing(name, (r) => (!r ? null : r.none ? t("Its rooms already have these names.")
    : tn(r.named, "Named {n} room on the robovac", "Named {n} rooms on the robovac"))), true));
  box.appendChild(row);
}
