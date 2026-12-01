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
//   2. Name the rooms     with its map lined up on the floor, and still lined up (the card's map check), each of the
//      from your plan     robot's own rooms is matched to the floor plan's by the floor they share (robot_names.py;
//                         the owner, 2026-11-29): the room it lies in; two rooms it covers, split along the plan's wall
//                         between them; two of its rooms in one of yours, merged or numbered; in none, its own name.
//                         Checked in a list, asked once, then done on the robot. A robot whose map is not saved is
//                         told naming needs its rooms, which come with its saved map; meanwhile its rooms come
//                         from the plan, cleaned as zones (§16).
//   3. Presets            the cleaning presets on this card, made of those rooms
//
// Drawn only where the status's driver block has a "setup" block (robot_dreame.DreameDriver.map_state; the WP5
// note of robot_contracts.md, §25), on the card an administrator opens, never on a wall (the card draws only the
// robot's state there). Calls only the robot_setup command (ws_robot_setup.py: map, names, backup, restore). Its words
// are group robot.
//
// Step 1 also keeps the saved map (the owner, 2026-11-30: one saved map per floor, made once): the map lined up with
// the floor and its backup on the robot (Back up now; the server backs it up after its rooms are named too); the
// robot showing another map: its saved map restored from its copy first, lining a new one up again second; Map again
// over it asked with its backup and that PadSpan lines the new map up from its dock while it maps.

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
/** The server's refusal of "names", where it differs from the card's own words (map_not_saved, segment_gone,
 *  rooms_changed and map_edit_unseen are robovac_works.js REFUSED_MORE's). */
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
  // Done with this step: a saved map, or rooms of its own. A working map it hasn't saved is not (no rooms on it yet).
  const complete = saved || su.has_rooms === true;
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
      : su.working && !complete ? "✗ " + t("The robot has a working map but hasn't saved it, so it has no rooms of its own yet. Map this floor saves the map and divides it into rooms; then step 2 gives them your room names.")
      : "✗ " + t("The robot has not saved a map yet: it saves one when a mapping run ends back on its dock by itself."));
    // Stopped away from its dock and not charging, its map not saved: said, with what to do (§15 step 3).
    if (su.stopped_away && !saved) line(t("The robot has stopped away from its dock and is not charging (its battery may have run out), so no map was saved. Put it back on its dock, let it charge, then map again."), C.warn);
    const linked = mapKept(kit, box, line, lineUp, s, su, st, saved);
    if (su.can_map === "not_supported") line(MAP_REFUSED.not_supported(), C.muted);
    else {
      // Over a saved map, mapping again can replace it (Tasshack's start_fast_mapping resets the map it shows): its
      // rooms' names and what was set on it in the maker's app, and its line-up with the floor. Over the saved map
      // lined up with this floor: its backup, and that PadSpan lines the new one up from its dock while it maps.
      const bk = su.backup && su.backup.at ? when(su.backup.at) : null;
      const ask = saved
        ? t("Map this floor again? The robot makes a new map, which can take the place of the one it has saved: its rooms' names and anything set on that map in its app (such as no-go zones) can be lost, and the new map must be lined up with your floor again before rooms are cleaned from PadSpan. It drives through every room it can reach, then goes back to its dock and saves its map there.")
          + (linked ? "\n\n" + (bk ? t("Its saved map is backed up on the robot ({date}) and can be restored from this card.", { date: bk })
            : t("Its saved map is not backed up yet: back it up first, so it can be restored from this card."))
            + " " + t("While it maps, PadSpan lines the new map up from its dock and keeps your rooms.") : "")
        : t("Send the robot to map this floor? It drives through every room it can reach, then goes back to its dock and saves its map there. Open the doors of the rooms it should map.");
      const map = async () => {
        if (!confirm(ask)) return null;
        try { await call("robot_setup", { action: "map" }); } catch (e) { throw worded(e, MAP_REFUSED); }
        return true;
      };
      // The Beacon improvement program on: the mapping run takes its 90 s readings too (the owner, 2026-11-30).
      if (s.beacon && s.beacon.on === true) line(t("The Beacon improvement program is on, so the robot can also stop for 90 s at a spot or two while it maps, for its beacon readings: at most 30 % added to the run."), C.muted);
      const row = mk("div", C.row);
      row.appendChild(button(complete || su.stopped_away ? t("Map again") : t("Map this floor"),
        doing(map, (r) => (r ? t("Mapping started: leave the robot be until it is back on its dock.") : null)), !complete, !!su.can_map));
      box.appendChild(row);
      // Why it can't go now, before anything is pressed (the leave-dock rule: charging on its dock, enough battery).
      if (su.can_map) line(why(MAP_REFUSED, su.can_map) || String(su.can_map), C.warn);
    }
  }

  // ── 2. Name the rooms from your floor plan ──
  step(t("2. Name the rooms from your floor plan"));
  const names = Array.isArray(su.names) ? su.names : [];
  // Why naming can't be done yet: the robot's own rooms come only with a saved map (step 1).
  const waits = su.has_rooms === false && !saved && !names.length && !su.mapping;
  if (waits) line(t("Naming isn't available yet: the robot has no rooms of its own until it has saved its map (step 1)."), C.muted);
  if (!(s.link && s.link.map)) {
    // The room each of its rooms lies in comes from its map lined up on the floor: that comes first.
    lineUp(t("First line the robot's map up with your floor: Mapping → Layout → Import from a robot vacuum"));
  } else if (saved && st.mapCheck) {
    // Its map no longer sits where it was lined up (or that can't be told): the rooms suggested through the old
    // line-up could be the wrong ones, and a name sent stays on the robot, so it is lined up again first.
    lineUp(t("The robot's map has moved since it was lined up with your floor (or PadSpan can't tell), so its rooms can't be matched to yours. Line it up again: Mapping → Layout → Import from a robot vacuum"));
  } else if (saved && su.mapping) {
    line(t("Its rooms are named once it is back on its dock with its map saved."), C.muted);
  } else if (saved && !mem.checked) {
    line(t("Checking the robot's map against your floor…"), C.muted);
  } else if (saved && !names.length) {
    // Saved, checked, and still none matched: its map camera could not be read for its rooms' floor.
    line(t("PadSpan couldn't read the robot's rooms from its map camera: open its card again in a minute."), C.warn);
  } else if (saved) {
    namesPart(kit, box, line, names, su, mem, st);
  } else {
    // Its map not saved (the owner's P10 today: no rooms at all): naming waits for its map; its presets meanwhile.
    if (!waits) line(t("Name rooms needs the robot's rooms; it gets them when it saves its map."), C.muted);
    if (s.presets && s.presets.can_rooms && Array.isArray(st.segments) && st.segments.length) {
      // Rooms of its own on a map it has not saved (one made again each run): its presets clean those, as the
      // presets below do; they are named here once its map is saved.
      line(t("The robot's map has rooms of its own, so presets clean those. They can be named here once it has saved its map."), C.muted);
    } else if (s.presets && s.presets.can_zones) {
      line(t("The robot's map has no rooms of its own yet, so its rooms come from your floor plan: presets clean each of them as a zone."), C.muted);
    } else {
      line(t("The robot's map has no rooms of its own yet, so only Full house can be offered."), C.muted);
    }
  }

  // ── 3. Presets ──
  step(t("3. Cleaning presets"));
  line(t("Full house is always there; named groups of rooms are set up under Cleaning presets, below."), C.muted);
  return box;
}

/** A date as the server keeps it ("2026-11-30 17:55", or ISO), to the minute. */
const when = (d) => String(d).replace("T", " ").slice(0, 16);

/**
 * Step 1's saved map as the link keeps it (robot_dreame.DreameDriver.map_state; the owner, 2026-11-30: one saved map
 * per floor, backed up on the robot, restored first). A line-up PadSpan made from its dock while it mapped
 * (setup.anchored), with the way to a closer fit. The robot showing another map (setup.map_differs, or the card's map
 * check saying it moved): said, then its saved map restored from its newest copy (asked first, robot_setup restore),
 * and only then lining a new map up again. Else its saved map lined up, its backup on the robot and Back up now
 * (robot_setup backup). Returns whether a saved map is lined up with this floor.
 */
function mapKept(kit, box, line, lineUp, s, su, st, saved) {
  const { mk, button, doing, call, C } = kit;
  const map = !!(s.link && s.link.map);
  if (su.anchored && map) {
    const n = Math.round(Math.abs(Number(su.anchored.turn_deg) || 0));
    lineUp(t("PadSpan lined the robot's new map up from its dock while it mapped (turned {n}°). Check it in Mapping → Re-fit for a closer fit.", { n }));
  }
  const lm = saved && map ? su.linked_map : null;
  if (!lm) return false;
  const name = lm.name || t("its saved map");
  const differs = su.map_differs === true || st.mapCheck === "map_changed";
  if (differs) {
    line(t("The robot shows a different map from the one lined up with this floor, or its map has moved. Restore the lined-up map from its copy first; line the new map up again only if that can't be done."), C.warn);
    const copy = Array.isArray(su.recovery) && su.recovery.length ? su.recovery[0] : null;
    if (copy) {
      const date = copy.date ? when(copy.date) : "…";
      const restore = async () => {
        if (!confirm(t("Restore {name} on the robot from its copy of {date}? The map it shows now is replaced by that copy. Leave the robot on its dock until it has done so.", { name, date }))) return null;
        try { await call("robot_setup", { action: "restore", index: copy.index }); } catch (e) { throw worded(e, MAP_REFUSED); }
        st.rooms = null;   // its map and the card's map check are read again
        return true;
      };
      const row = mk("div", C.row);
      row.appendChild(button(t("Restore {name} from its copy of {date}", { name, date }),
        doing(restore, (r) => (r ? t("Restoring the map on the robot: the card shows it once the robot has.") : null)), true));
      box.appendChild(row);
    } else {
      line(t("The robot holds no copy of the map lined up with this floor, so it can't be restored from here."), C.muted);
    }
    lineUp(t("Or line the robot's map up with your floor again: Mapping → Layout → Import from a robot vacuum"));
    return true;
  }
  line("✓ " + (lm.name ? t("{name} is the robot's saved map, lined up with this floor.", { name: lm.name })
    : t("The robot's saved map is lined up with this floor.")));
  const bk = su.backup && su.backup.at ? when(su.backup.at) : null;
  line(bk ? t("Backed up on the robot: {date}", { date: bk }) : t("Not backed up yet"), C.muted);
  const backup = async () => {
    try { await call("robot_setup", { action: "backup" }); } catch (e) { throw worded(e, MAP_REFUSED); }
    return true;
  };
  const row = mk("div", C.row);
  row.appendChild(button(t("Back up now"), doing(backup, (r) => (r ? t("Backed up on the robot.") : null)), false));
  box.appendChild(row);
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
 * question says all of it before anything is sent (robot_setup names, with splits and merges).
 */
function namesPart(kit, box, line, names, su, mem, st) {
  const { mk, button, doing, call, C } = kit;
  const id = (g) => String(g.segment_id);
  const byId = new Map(names.map(g => [id(g), g]));
  const nameOf = (k) => (byId.get(k) ? byId.get(k).robot_name || k : k);
  const rooms = [];
  for (const r of [...(Array.isArray(st.zoneRooms) ? st.zoneRooms : []), ...names.map(g => g.room)]) if (r && !rooms.includes(r)) rooms.push(r);
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  mem.split = mem.split || {};
  mem.how = mem.how || {};
  const chosen = (g) => (has(mem.choice, id(g)) ? mem.choice[id(g)] : g.room || "");
  const splitting = (g) => g.case === "split" && !!g.wall && (has(mem.split, id(g)) ? mem.split[id(g)] : true);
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
  line(t("Each of the robot's rooms gets the room of your floor plan it lies in. Check them, then name them on the robot."), C.muted);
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
      if (g.merge) opts.push(["merge", t("Merge them into one {room}", { room: g.room })]);
      row.appendChild(pick(opts, how(g), (v) => { mem.how[k] = v; }));
      box.appendChild(row);
      if (!g.merge) line(t("They don't touch on the robot's map, so it can't merge them."), C.muted);
      continue;
    }
    const row = mk("div", C.row);
    row.setAttribute("data-segment", id(g));
    row.appendChild(mk("span", "font-size:12px;min-width:110px", `${g.robot_name || id(g)} →`));
    const sel = pick([["", t("(keep its name)")], ...rooms.map(r => [r, r])], chosen(g), (v) => { mem.choice[id(g)] = v; });
    if (g.case === "split" && g.wall) {
      // One of its rooms over two of yours: split along your wall between them, then each part named.
      const [a, b] = g.rooms;
      row.appendChild(pick([["split", t("Split it along your wall into {a} and {b}", { a, b })], ["one", t("Keep it one room")]],
        splitting(g) ? "split" : "one", (v) => { mem.split[id(g)] = v === "split"; sel.disabled = v === "split"; }));
      sel.disabled = splitting(g);
      row.appendChild(sel);
      box.appendChild(row);
      line(t("{a} and {b} are one room on the robot.", { a, b }), C.muted);
      continue;
    }
    row.appendChild(sel);
    box.appendChild(row);
    if (g.case === "split") line(t("It covers {rooms}, and your floor plan has no wall between them to split it along, so it gets the larger one's name.", { rooms: listed(g.rooms) }), C.muted);
    else if (g.case === "none") line(t("It lies in none of your rooms, so it keeps its own name unless you pick one."), C.muted);
  }
  // Matched by its rooms' boxes (its live map): said, with the way to an exact match.
  if (su.names_from === "boxes") line(t("PadSpan matched the robot's rooms by their outer edges only. For an exact match, turn on its \"Map data\" camera in Home Assistant."), C.muted);

  const name = async () => {
    const send = [], splits = [], merges = [], ask = [];
    let parts = 0;
    for (const g of names) {
      const grp = group(g);
      if (splitting(g)) {
        splits.push(id(g)); parts += 2;
        ask.push(t("{a} and {b} are one room on the robot: split it along your wall?", { a: g.rooms[0], b: g.rooms[1] }));
      } else if (grp && how(g) === "merge") {
        if (grp[0] !== id(g)) continue;
        merges.push(grp.slice()); parts += 1;
        ask.push(t("{rooms} are all your {room} on the robot: merge them into one?", { rooms: listed(grp.map(nameOf)), room: g.room }));
      } else {
        const want = grp ? numbered(g.room, grp.length)[grp.indexOf(id(g))] : chosen(g);
        if (want && want !== g.robot_name) send.push({ segment_id: id(g), name: want });
      }
    }
    if (!send.length && !splits.length && !merges.length) return { none: true };
    const n = send.length + parts;
    ask.push(tn(n, "Then name {n} room on the robot.", "Then name {n} rooms on the robot."));
    if (splits.length || merges.length) ask.push(t("Its cleaning presets made of these rooms may need setting up again."));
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
  row.appendChild(button(t("Name them on the robot"), doing(name, (r) => (!r ? null : r.none ? t("Its rooms already have these names.")
    : tn(r.named, "Named {n} room on the robot", "Named {n} rooms on the robot"))), true));
  box.appendChild(row);
}
