// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md, "Beacons, scanners
// and people from photos"): what PadSpan tracks, in the house, live (P6).
//
//   scanners  a scanner with a look (the 3D file's devices[address].recipe)
//             stands where the map keeps it (scanner_positions_m, at its own
//             height z_m: presence uses those, so 3D only reads them); with
//             Show tags & scanners on, every placed scanner does, as a small
//             plain box when it has no look
//   names     a tag's, a soft marker's, a robovac's: beside its dot, set off
//             it on the screen where the 3D placer puts it (every map's rule:
//             stepped aside with a thin line back, dots on each other one chip
//             a tap opens); this layer draws them where it is told (names())
//   tags      with Show tags & scanners on, every tag the flat Atlas shows
//             (named or identified, with a place now) is drawn where PadSpan
//             tracks it, with its name over it and a faint ring on the floor
//             that is wider the less sure its spot is (Overview's own ring);
//             its look if it has one, a small plain tag if not
//   people    with Show people on, each Home Assistant person found through
//             the phone or tag they carry walks to it: their figure
//             (figures["person.x"]) if they have one, a soft marker if not
//             (what is someone's is drawn as them, not as a tag too). The
//             soft marker keeps the name of what places them, as the tag
//             would show it ("Sam · Keys", "Sam's phone"); no names at
//             whole-house zoom, where tags' are left out too. What
//             each carries can be picked (settings.atlas_3d_carries, People
//             & devices): picked, it is theirs, whatever the names say. One
//             known only by its room, while they are home, stands in the
//             middle of that room (room_spot.js, Overview's own rule), nudged
//             apart from others there, dimmed, and their card says "room only"
//   pinned    a tag pinned on the map (model.beacon_positions_m) stands at
//             its pin, never wandering with each reading
//   robots    a robovac's own tag (the snapshot's vacuum.tag_key, while it
//             rides on it) is drawn as the robovac, not as a tag too
//
// Tags and people read the live snapshot Overview already reads, handed in
// by the view (one read for both); with both off, nothing of it is read or
// drawn. Someone walking is drawn on the view's live clock, at most every
// WALK_MS; standing still, nothing is drawn. A tapped tag or scanner says
// what it is (pickable: its name, room, when last seen, which scanners hear
// it), all from the snapshot and the map already here. Imports no three.js:
// the view hands it in, with the builders.
//
// Trails (people_trails.js, off unless that screen turned them on): where each
// person and tag drawn went in the last half hour, a ribbon on its floor in
// its own colour, fading with age. Each lies on the floor it was walked on,
// so only the floors showing show theirs.
//
// Whether someone is home is person_home.js's one rule (the server's
// occupancy count and Vacation Mode use the same): "home", a room PadSpan
// knows, a zone at home, or "unknown" while their own device is placed here.

const _q = new URL(import.meta.url).search;
// What is not the 3D view's own (the panel's modules: its words, the Atlas's code, the cards it shares) is asked for
// under the page's stamp, never this view's &retry=n: after a failed download only the 3D view's own files are
// asked for again, and the page keeps one copy of the rest (lights_map.js _laLoad).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { middleOf, roomStagger, spotIn } = await import(`./room_spot.js${_shared}`)
  .catch(() => import(`./room_spot.js${_q}`));
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
const { homeZones, knownRooms, personIsHome } = await import(`./person_home.js${_q}`);
// "Floor unsure" in the words every screen uses (placed.js).
const { placedLine } = await import(`./placed.js${_shared}`)
  .catch(() => import(`./placed.js${_q}`));
export { roomStagger };

/** How often someone walking is drawn (ms), by profile. */
export const WALK_MS = { high: 40, low: 100 };
const WALK_SPEED = 1.3;                    // m/s: a stroll across a room
const JUMP_M = 8;                          // further than this (or another floor): there at once
const TURN_RAD_S = 7;                      // a lifelike figure turns this fast (rad/s): about a quarter turn in a fifth of a second
const WALK_EASE_M = 0.35;                  // a lifelike figure's walk grows from standing, and ends in it, over this far
// Into another room someone walks through a door (a door, doorway or open
// edge of the walls), not through the wall: to a point this far before it on
// their side, through, and on (doorRoute). Two rooms with no door drawn
// between them but a wall they share are crossed at its middle, square to it,
// counted this much longer, so a real door a little further on wins.
export const DOOR_STEP_M = 0.4, NO_DOOR_COST_M = 3;
// Standing still: a lifelike figure placed in the same spot by SIT_AFTER_READS
// reads of the live snapshot in a row (one every few seconds) within
// SIT_REACH_M of a free seat (ctx.seats: a sofa's, a chair's, a bench's) walks
// to it and sits, over SIT_MS; they stay seated while PadSpan places them
// within SIT_KEEP_M of it, and get up (SIT_MS) before walking anywhere else.
// On High, one standing has an idle moment (a weight shift, a look round) of
// IDLE_MS at every IDLE_EVERY_READS-th read. Decided at a read, run on the
// view's clock: between moments nothing is drawn, as before.
export const SIT_AFTER_READS = 2, SIT_REACH_M = 1.3, SIT_KEEP_M = 1.6, SIT_MS = 900;
export const IDLE_MS = 1800, IDLE_EVERY_READS = 2;
const IDLE_KINDS = ["shift_l", "look_r", "shift_r", "look_l"];
const PASSES = new Set(["door", "doorway", "open"]);
const CARRY_H = 0.9;                       // a beacon's height above its floor: in a pocket, on keys
const SCANNER_Z = 2.2;                     // a scanner with no height: the map's own default
const MARKER = "#7dd3fc";                  // someone with no figure: a soft marker
const TAG = "#5eead4";                     // a tag: the flat Atlas's beacon teal
const SCANNER = "#cbd5e1";                 // a plain scanner
// A tag is a few centimetres: drawn at least this big (m) so it can be seen
// from across the house; a scanner too.
const SHOWN_M = { beacon: 0.22, scanner: 0.16 };
/** The ring under a tag (m): this wide when PadSpan is sure of its spot,
 *  growing to the other when it is not (Overview's ring, 10 to 34 px). */
export const HALO_M = [0.3, 1.5];
const LABEL_PX = 22;                       // a tag's name: this tall on screen, any distance, either camera
const HEARD_MAX = 4;                       // scanners named in a tag's card
const RIBBON_M = 0.08, TRAIL_LIFT = 0.025;   // a trail: this wide, this far over its floor (m)
// Someone known only by their room: where in it they stand is room_spot.js's
// (the Overview's too), and they are drawn this opaque.
export const ROOM_ONLY_OPACITY = 0.55;
export const ROOM_ONLY_WORDS = "Room only: PadSpan knows the room, not the spot";

const fin = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const low = (v) => String(v || "").trim().toLowerCase();

/**
 * What the live snapshot (Overview's, live_snapshot) tracks with a place:
 * {key, label, x, y, floor_id, linked: [entity ids], shown (named or
 * identified: the flat Atlas shows it), beacon (a tag's kind), room, age
 * (s since last heard), sure (0..1, how sure the spot is, or null), heard:
 * [{source, rssi}], roomOnly, away (the snapshot's own word), unsure (its
 * floor unsure: placed.js's line, only then)}. Not stale,
 * not a ghost; the same "a place it truly knows" rule as the flat Atlas's
 * beacons. After those, the ones known only by their room (roomOnly, x and y
 * null), as Overview places them.
 */
export function trackedOf(snapshot){
  const list = snapshot && snapshot.objects && Array.isArray(snapshot.objects.list) ? snapshot.objects.list : [];
  const out = [], byRoom = [];
  for (const o of list) {
    if (!o || typeof o !== "object" || o._stale || o._ghost) continue;
    const x = fin(o.x_m), y = fin(o.y_m), key = String(o.key || o.address || o.entity_id || "");
    const room = typeof o.room === "string" ? o.room : "", placed = x !== null && y !== null;
    if (!key || (!placed && !room)) continue;
    (placed ? out : byRoom).push({ key, x: placed ? x : null, y: placed ? y : null, roomOnly: !placed, floor_id: o.floor_id || null,
               linked: Array.isArray(o.linked_entities) ? o.linked_entities.map(String) : [],
               label: String(o.best_name || o.user_label || o.private_ble_name || o.name || ""), shown: !!(o.user_label || o.identified),
               beacon: o.kind === "ble" || o.kind === "private_ble" || o.kind === "ibeacon",
               room, age: fin(o.age_s), sure: fin(o.knn_confidence), away: !!o.away,
               heard: (Array.isArray(o.sources) ? o.sources : []).map(s => (s && typeof s === "object" ? { source: String(s.source || ""), rssi: fin(s.rssi) } : { source: String(s || ""), rssi: null }))
                 .filter(s => s.source) });
    // A tag lent to a guest (o.guest, only while Guest tags are on): who has it.
    if (o.guest && o.guest.name) { const to = placed ? out : byRoom; to[to.length - 1].guest = String(o.guest.name); }
    // Its floor unsure (presence_coordinator._placed): the room stays, the card says where else it may be.
    if (placed && o.floor_split === true) out[out.length - 1].unsure = placedLine(o).text;
    // Who carries it, by the snapshot's own word (snapshot_builder.mark_followed_and_carried): carriedOf reads it.
    if (Array.isArray(o.carried_by) && o.carried_by.length) { const to = placed ? out : byRoom; to[to.length - 1].carriedBy = o.carried_by.map(String); }
  }
  return out.concat(byRoom);
}

/** A linked robot vacuum (snapshot.vacuum, only there while its link is on,
 *  vacuum_import.py): drawn on the floor, where its own map says it is,
 *  whenever the snapshot is read, Show people and Show tags & scanners or
 *  not (the robot's own read: the host's `robot` reader). A tap shows this
 *  small card; a hold opens its robovac card (robovac_card.js, 2026-11-24).
 *  Null when there is none. */
export function vacuumOf(snapshot){
  return vacuumsOf(snapshot)[0] || null;
}

/** Every robot vacuum to draw (2026-12-01, robot_fleet.py: up to five in a house). With two robots or more the
 *  snapshot lists each with its spot (snapshot.vacuums: its robot id and name): each drawn under its own name, robot
 *  1's key "vacuum" as it always was, another's "vacuum:<id>", each with its robot (a hold opens ITS card). With one
 *  robot there is no such list: snapshot.vacuum alone, "Robot vacuum", exactly as before. */
export function vacuumsOf(snapshot){
  const list = snapshot && Array.isArray(snapshot.vacuums) ? snapshot.vacuums : null;
  if (!list) { const one = vacuumItem(snapshot && snapshot.vacuum, "1", null); return one ? [one] : []; }
  return list.map(v => vacuumItem(v, v && v.robot ? String(v.robot) : "1", v && typeof v.name === "string" && v.name ? v.name : null))
    .filter(Boolean);
}

/** A tracked item's key is a robot vacuum's ("vacuum", or "vacuum:<id>" for robot 2 to 5). */
export const isVacuumKey = (key) => key === "vacuum" || (typeof key === "string" && key.startsWith("vacuum:"));

function vacuumItem(v, robot, name){
  const x = fin(v && v.x_m), y = fin(v && v.y_m);
  if (x === null || y === null) return null;
  // How far its clean has got: a badge beside it (the flat Atlas) or in its name's pill (3D), and a line on its card.
  const pct = vacuumPct(v);
  const lines = [t("Where its own map says it is"), seenText(fin(v.ts) !== null ? Date.now() / 1000 - v.ts : null) || t("Seen just now"),
                 t("Hold it for its card")];
  if (pct !== null) lines.splice(1, 0, t("{n} % of this clean done", { n: pct }));
  const label = name || t("Robovac");
  // Its own tag (the Beacon program's, while it rides on it: snapshot_builder.py) is drawn as it, not as a tag too.
  const tag = typeof v.tag_key === "string" && v.tag_key ? v.tag_key : null;
  return { key: robot === "1" ? "vacuum" : `vacuum:${robot}`, kind: "beacon", recipe: null, floor_id: v.floor_id || null, x, y, z: 0.05, centre: true,
           name: label, halo: haloOf(1), pct, badge: pct === null ? null : `${pct} %`, tag,
           ...(robot !== "1" ? { robot } : {}), card: { title: label, lines } };
}

/** How far the robot's clean has got (snapshot.vacuum.progress, robot_progress.py: there only while it cleans or
 *  holds a clean paused, and only with a number PadSpan stands by: the robot's own, or its estimate), as a whole
 *  percent held to 0-99 (not done until the clean ends), or null: no badge. */
export function vacuumPct(v){
  const p = v && v.progress && typeof v.progress === "object" ? fin(v.progress.pct) : null;
  return p === null ? null : Math.max(0, Math.min(99, Math.round(p)));
}

/** What each person carries (settings.atlas_3d_carries, picked in People &
 *  devices): {"person.x": [tracked keys]}, read tolerantly. */
export function carriesOf(raw){
  const out = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  for (const [eid, keys] of Object.entries(raw)) {
    if (!eid.startsWith("person.") || !Array.isArray(keys)) continue;
    const list = [...new Set(keys.filter(k => typeof k === "string" && k))];
    if (list.length) out[eid] = list;
  }
  return out;
}
/** What each person carries by the snapshot's own word, for a screen whose settings carry no atlas_3d_carries
 *  (each tracked thing's carriedBy: its people, snapshot_builder.mark_followed_and_carried): {"person.x": [tracked
 *  keys]}, in the snapshot's order. It needs no key, so it is what a screen without the phones' keys goes by (a
 *  phone's key is an administrator's alone). */
export function carriedOf(tracked){
  const out = {};
  for (const o of tracked || []) for (const eid of (o && Array.isArray(o.carriedBy) ? o.carriedBy : [])) {
    if (typeof eid === "string" && eid.startsWith("person.") && o.key && !(out[eid] || []).includes(o.key)) (out[eid] = out[eid] || []).push(o.key);
  }
  return out;
}
/** Who keeps each picked thing: the first person (by id, the order people
 *  are matched in) to have picked it. → Map(key → person id). */
export function carriesOwners(carries, ids){
  const C = carriesOf(carries), owner = new Map();
  for (const eid of [...(ids || Object.keys(C))].sort()) for (const k of C[eid] || []) if (!owner.has(k)) owner.set(k, eid);
  return owner;
}

/**
 * Each Home Assistant person, and the tracked thing that is theirs (or
 * null): what they carry when it was picked for them (carries; nothing else
 * then), else the phone or tag behind their person entity (its device
 * trackers), or one named as they or their trackers are — how PadSpan
 * already places known people (ws_occupancy.py). A tracker two people share
 * (pixel and remote on one phone, a tablet in the hall) places only the
 * first of them by id, who has no picks; the others are found by their own
 * trackers and names alone. Each tracked thing is someone's once; a thing
 * picked for two people stays with the first (lost: [{key, keptBy}] for the
 * other). One with a place wins over one known only by its room.
 */
export function peopleOf(states, tracked, carries){
  const st = states && typeof states === "object" ? states : {};
  const pool = tracked || [], byKey = new Map(pool.map(o => [o.key, o]));
  const ids = Object.keys(st).filter(e => e.startsWith("person.")).sort();
  // Who carries what: the settings' (People & devices' picks, changed at once there), or, for a screen given none,
  // the snapshot's own word (carriedOf).
  const C = carries && typeof carries === "object" && !Array.isArray(carries) ? carriesOf(carries) : carriedOf(pool);
  const owner = carriesOwners(C, ids);
  const taken = new Set(owner.keys()), out = [];
  const attrs = (eid) => (st[eid] && st[eid].attributes) || {};
  const trackersOf = (eid) => { const a = attrs(eid); return [...(Array.isArray(a.device_trackers) ? a.device_trackers : []), a.source].filter(Boolean).map(String); };
  // Each tracker's first person (by id) among those with no picks: theirs alone.
  const firstOn = new Map();
  for (const eid of ids) if (!C[eid]) for (const t of trackersOf(eid)) if (!firstOn.has(t)) firstOn.set(t, eid);
  for (const eid of ids) {
    const a = attrs(eid);
    const trackers = new Set(trackersOf(eid).filter(t => firstOn.get(t) === eid));
    const mine = C[eid] || null;
    let at = null, lost = [];
    if (mine) {
      const things = mine.filter(k => owner.get(k) === eid).map(k => byKey.get(k)).filter(Boolean);
      at = things.find(o => !o.roomOnly) || things[0] || null;
      lost = mine.filter(k => owner.get(k) !== eid).map(k => ({ key: k, keptBy: owner.get(k) }));
    } else {
      const names = new Set([low(a.friendly_name || eid.slice(7).replace(/_/g, " "))]);
      for (const t of trackers) {
        const fn = st[t] && st[t].attributes && st[t].attributes.friendly_name;
        if (fn) names.add(low(fn));
        names.add(low(t.split(".").slice(1).join(".").replace(/_/g, " ")));
      }
      names.delete("");
      at = pool.find(o => !taken.has(o.key) && (o.linked.some(e => trackers.has(e)) || (o.label && names.has(low(o.label))))) || null;
      if (at) taken.add(at.key);
    }
    out.push({ eid, name: String(a.friendly_name || eid), at, carries: mine, lost });
  }
  return out;
}

/** A room's middle on the map: Overview's own (room_spot.js middleOf: the
 *  mean of its corners when that is inside it, else the point furthest inside
 *  it; a round room's centre). {x, y, floor_id, pts (its outline, or null)},
 *  or null for no such room. */
export function roomMiddle(model, room){
  const g = model && model.room_geometry_m && typeof model.room_geometry_m === "object" ? model.room_geometry_m[room] : null;
  if (!g || typeof g !== "object") return null;
  const floor_id = String(g.floor_id || "main");
  if (g.type === "circle") {
    const x = fin(Number(g.cx_m)), y = fin(Number(g.cy_m));
    return x === null || y === null ? null : { x, y, floor_id, pts: null };
  }
  const pts = Array.isArray(g.points_m) ? g.points_m.map(p => [Number(p && p[0]), Number(p && p[1])]) : [];
  const mid = middleOf(pts);
  return mid ? { x: mid[0], y: mid[1], floor_id, pts } : null;
}
/** A tag's pin on the map (model.beacon_positions_m): {x, y, floor_id, z}, or null. */
export function pinOf(model, key){
  const b = model && model.beacon_positions_m && typeof model.beacon_positions_m === "object" ? model.beacon_positions_m[key] : null;
  const x = fin(b && b.x_m), y = fin(b && b.y_m);
  return x === null || y === null ? null : { x, y, floor_id: b.floor_id || null, z: fin(b.z_m) };
}

/** How wide a tag's ring is (m) for how sure PadSpan is of its spot (0..1;
 *  not known: as unsure as it gets). */
export function haloOf(sure){
  const c = Math.max(0, Math.min(1, fin(sure) ?? 0));
  return Math.round((HALO_M[0] + (1 - c) * (HALO_M[1] - HALO_M[0])) * 1000) / 1000;
}
/** When something was last heard, said plainly ("" when not known). */
export function seenText(age){
  const a = fin(age);
  if (a === null || a < 0) return "";
  if (a < 10) return t("Seen just now");
  if (a < 90) return t("Seen {n} s ago", { n: Math.round(a) });
  if (a < 5400) return t("Seen {n} min ago", { n: Math.round(a / 60) });
  return t("Seen {n} h ago", { n: Math.round(a / 3600) });
}
/** A scanner's name: the one name the panel gives it everywhere (the live
 *  radio's display_name), else its room on the map and the end of its
 *  address ("Living Room scanner (D7:1E)"). */
export function scannerName(addr, model, radios){
  const live = Array.isArray(radios) ? radios.find(r => r && String(r.source || "") === String(addr || "")) : null;
  if (live && live.display_name) return live.display_name;
  const info = model && model.scanners && typeof model.scanners === "object" ? model.scanners[addr] : null;
  const end = String(addr || "").slice(-5);
  return info && info.room ? t("{room} scanner ({end})", { room: info.room, end }) : t("Scanner {id}", { id: addr });
}
/** What a tapped tag says: {title, lines}. Its room (its floor unsure, that
 *  too), when last heard, and which scanners hear it, the strongest first;
 *  pinned, that it is, and how far from its pin PadSpan reads it now. */
export function tagCard(o, model, pin, radios){
  const lines = [o.room ? t("In {room}", { room: o.room }) : t("Room not known")];
  if (o.unsure) lines.push(o.unsure);
  if (pin) {
    lines.push(t("Pinned on the map: it stands at its pin"));
    if (!o.roomOnly && fin(o.x) !== null) lines.push(t("PadSpan reads it {m} m from its pin", { m: (Math.round(Math.hypot(o.x - pin.x, o.y - pin.y) * 10) / 10).toFixed(1) }));
  }
  const seen = seenText(o.age);
  if (seen) lines.push(seen);
  const heard = (o.heard || []).slice().sort((a, b) => (b.rssi ?? -999) - (a.rssi ?? -999));
  if (heard.length) {
    const names = heard.slice(0, HEARD_MAX).map(s => scannerName(s.source, model, radios).replace(/ scanner \(/, " ("));
    lines.push(t("Heard by: {names}", { names: names.join(", ") + (heard.length > HEARD_MAX ? " " + t("and {n} more", { n: heard.length - HEARD_MAX }) : "") }));
  } else lines.push(t("No scanner hears it right now"));
  // A guest's tag: the guest's name leads, the tag's own label right under it.
  if (o.guest) { lines.unshift(t("Guest tag: {name}", { name: o.label || "Tag" })); return { title: t("{name} (Guest)", { name: o.guest }), lines }; }
  return { title: o.label || "Tag", lines };
}
const clockOf = (t) => {
  const d = new Date(t), now = new Date();
  const hm = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === now.toDateString() ? hm : `${d.toLocaleDateString([], { weekday: "short" })} ${hm}`;
};

const STATE_WORD = { home: () => t("Home"), not_home: () => t("Away") };
/** What a tapped person says, in both views: who, where, and since when;
 *  known only by their room, that it is only the room. */
export function personCard(P, st, roomSince){
  const lines = [];
  const room = P.at && P.at.room ? P.at.room : "";
  lines.push(room ? (roomSince ? t("In {room} since {time}", { room, time: clockOf(roomSince) }) : t("In {room}", { room })) : t("Room not known"));
  if (P.at && P.at.roomOnly) lines.push(t("Room only: PadSpan knows the room, not the spot"));
  if (st && st.state && st.last_changed) {
    const w = STATE_WORD[st.state] ? STATE_WORD[st.state]() : String(st.state).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
    const when = Date.parse(st.last_changed);
    if (Number.isFinite(when)) lines.push(t("{state} since {time}", { state: w, time: clockOf(when) }));
  }
  const seen = seenText(P.at && P.at.age);
  if (seen) lines.push(seen);
  return { title: P.name, lines };
}
/** What a tapped scanner says: where it is and how high. */
export function scannerCard(addr, model, z, radios){
  const info = model && model.scanners && typeof model.scanners === "object" ? model.scanners[addr] : null;
  return { title: scannerName(addr, model, radios), lines: [info && info.room ? t("In {room}", { room: info.room }) : t("On the map"), t("{m} m above the floor", { m: (Math.round(z * 100) / 100).toFixed(2) })] };
}

/** What is drawn now, Live Aboard's and the flat Atlas's alike (the sidebar's
 *  Show people and Show tags & scanners): d = {model, looks (the 3D file's
 *  devices), figures, snapshot, states, people, tags, carries (settings.
 *  atlas_3d_carries), scanners (Live Aboard's ⋯ list)}. Each {key, kind: "scanner" | "beacon" | "person",
 *  floor_id, x, y, z, ...}; a pinned tag pinned: true, someone known only by
 *  their room dim: true (and person: who they are, for their card). */
export function wantedOf(d){
  const out = [];
  const looks = d.looks && typeof d.looks === "object" ? d.looks : {};
  const lookOf = (k) => (looks[k] && looks[k].recipe && typeof looks[k].recipe === "object" ? looks[k].recipe : null);
  const radios = (d.snapshot && d.snapshot.ble && d.snapshot.ble.radios) || null;
  const sp = d.model && d.model.scanner_positions_m && typeof d.model.scanner_positions_m === "object" ? d.model.scanner_positions_m : {};
  // d.scanners (Live Aboard's ⋯ list, this screen): true every placed scanner,
  // false none; unset, those with a look, and every one with tags on.
  for (const [addr, s] of Object.entries(sp)) {
    const r = lookOf(addr), x = fin(s && s.x_m), y = fin(s && s.y_m);
    if (d.scanners === false || (!r && !d.tags && d.scanners !== true) || x === null || y === null) continue;
    const z = fin(s.z_m) ?? SCANNER_Z;
    out.push({ key: "scanner:" + addr, kind: "scanner", recipe: r, floor_id: s.floor_id, x, y, z, centre: true,
               card: scannerCard(addr, d.model, z, radios) });
  }
  // The robot vacuum: drawn while its link is on, whatever people and tags show (the owner, 2026-11-24: its card
  // must always be one hold away).
  const robots = vacuumsOf(d.snapshot);
  for (const v of robots) out.push(v);
  if (!d.people && !d.tags) return out;
  const tracked = trackedOf(d.snapshot);
  const people = d.people ? peopleOf(d.states, tracked, d.carries) : [];
  // What is drawn as what carries it (a person, a robovac) is not drawn as a tag too.
  const theirs = new Set([...people.filter(P => P.at).map(P => P.at.key), ...robots.map(v => v.tag).filter(Boolean)]);
  // A robovac drawn for its tag is in the tag's room (the words "Who is in which room" read: map_text.js).
  for (const v of robots) { const o = v.tag ? tracked.find(x => x.key === v.tag) : null; if (o && o.room) v.room = o.room; }
  if (d.tags) {
    for (const o of tracked) {
      const r = lookOf(o.key), pin = pinOf(d.model, o.key);
      if (!o.beacon || !(o.shown || r) || theirs.has(o.key) || (o.roomOnly && !pin)) continue;
      out.push({ key: "beacon:" + o.key, kind: "beacon", recipe: r, floor_id: pin ? pin.floor_id || o.floor_id : o.floor_id,
                 x: pin ? pin.x : o.x, y: pin ? pin.y : o.y, z: pin && pin.z !== null ? pin.z : CARRY_H, centre: true, pinned: !!pin,
                 name: o.label || "Tag", halo: haloOf(pin ? 1 : o.sure), card: tagCard(o, d.model, pin, radios), room: o.room });
      if (o.guest) Object.assign(out[out.length - 1], { name: `${o.guest} · ${t("Guest")}`, guest: true });
    }
  }
  const figs = d.figures && typeof d.figures === "object" ? d.figures : {};
  // Where people already stand: those PadSpan places first, then each one
  // known only by a room, so none stands on another.
  const stands = people.filter(P => P.at && !P.at.roomOnly).map(P => ({ x: P.at.x, y: P.at.y, floor_id: P.at.floor_id }));
  // Who is home: the one rule (person_home.js), read once for everyone.
  const home = people.some(P => P.at && P.at.roomOnly) ? { rooms: knownRooms(d.model, d.snapshot), zones: homeZones(d.states) } : null;
  for (const P of people) {
    if (!P.at) continue;
    const f = figs[P.eid] && figs[P.eid].params && typeof figs[P.eid].params === "object" ? figs[P.eid].params : null;
    let at = { x: P.at.x, y: P.at.y, floor_id: P.at.floor_id };
    if (P.at.roomOnly) {
      // A room is a guess made from where they were: it says nothing of
      // someone who is out (a tracker Home Assistant keeps in a room for
      // good, a room a tag is set to): only while they are home. "unknown"
      // is home while the thing that is theirs is a radio PadSpan hears in
      // the house now, never an HA entity's room.
      const st = d.states && d.states[P.eid];
      if (!st || !personIsHome(st.state, { ...home, placed: P.at.beacon && !P.at.away })) continue;
      const mid = roomMiddle(d.model, P.at.room);
      if (!mid) continue;                     // a room not on the map (away, outside): nowhere to stand
      at = spotIn(mid, stands);
      stands.push(at);
    }
    out.push({ key: P.eid, kind: "person", figure: f, floor_id: at.floor_id, x: at.x, y: at.y, z: 0, centre: false,
               dim: !!P.at.roomOnly, person: P, name: personName(P) });
  }
  return out;
}

/** The name of a person drawn (shown over a soft marker; a figure is them):
 *  who they are and what places them, when the views name that (a tag they
 *  would show as: named or identified), saying no name twice: "Sam · Keys",
 *  "Sam's phone" (it says whose), "Sam". */
export function personName(P){
  const who = String(P.name || ""), what = P.at && P.at.shown ? String(P.at.label || "").trim() : "";
  const words = (s) => low(s).split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const mine = new Set(words(what)), whose = words(who);
  if (!what || low(what) === low(who)) return who;
  return whose.length && whose.every(w => mine.has(w)) ? what : `${who} · ${what}`;
}

/** Whose trail each drawn person or tag shows (want: wantedOf's), in a
 *  steady order for their colours: [{key (drawn), thing (Traceback's key)}].
 *  Not scanners, not a pinned tag, not someone known only by their room. */
export function trailOwners(want){
  const out = [];
  for (const w of want || []) {
    if (w.kind === "person" && !w.dim && w.person && w.person.at && !w.person.at.roomOnly) out.push({ key: w.key, thing: w.person.at.key });
    else if (w.kind === "beacon" && !w.pinned) out.push({ key: w.key, thing: w.key.slice("beacon:".length) });
  }
  return out.sort((a, b) => a.key.localeCompare(b.key));
}

/** The ways from room to room on one floor: rooms [{pts}] (plan metres),
 *  walls [{x0, y0, x1, y1, nx, ny, kind, shared}] (the floor's wall pieces),
 *  inPoly(x, y, P). Each door, doorway or open edge with a room either side;
 *  then for each two rooms that share a wall but have no door between them,
 *  the middle of the longest stretch of it they share (at least a door wide).
 *  [{a, b (room indices), pa, pb (a point DOOR_STEP_M into each), cost}]. Pure. */
export function doorLinks(rooms, walls, inPoly){
  const roomOf = (x, y) => rooms.findIndex(r => r && Array.isArray(r.pts) && r.pts.length >= 3 && inPoly(x, y, r.pts));
  const out = [], plain = new Map(), linked = new Set();
  for (const w of walls || []) {
    if (!w) continue;
    const L = Math.hypot(w.x1 - w.x0, w.y1 - w.y0), door = PASSES.has(w.kind);
    if (L < (door ? 0.3 : 0.8) || (!door && (w.kind !== "wall" || !w.shared))) continue;
    const nl = Math.hypot(w.nx, w.ny) || 1, nx = w.nx / nl, ny = w.ny / nl, mx = (w.x0 + w.x1) / 2, my = (w.y0 + w.y1) / 2;
    const pa = [mx + nx * DOOR_STEP_M, my + ny * DOOR_STEP_M], pb = [mx - nx * DOOR_STEP_M, my - ny * DOOR_STEP_M];
    const a = roomOf(pa[0], pa[1]), b = roomOf(pb[0], pb[1]);
    if (a < 0 || b < 0 || a === b) continue;
    const pair = a < b ? `${a}:${b}` : `${b}:${a}`;
    if (door) { out.push({ a, b, pa, pb, cost: 2 * DOOR_STEP_M }); linked.add(pair); }
    else if (!plain.has(pair) || plain.get(pair).L < L) plain.set(pair, { a, b, pa, pb, cost: 2 * DOOR_STEP_M + NO_DOOR_COST_M, L });
  }
  for (const [pair, l] of plain) if (!linked.has(pair)) out.push({ a: l.a, b: l.b, pa: l.pa, pb: l.pb, cost: l.cost });
  return out;
}
/** The way from `from` to `to` ([x, y], plan metres) through the doors
 *  (doorLinks): the points to walk through before `to`, or [] (the same room,
 *  either outside every room, or no way through: straight, as before). Pure. */
export function doorRoute(rooms, links, from, to, inPoly){
  const roomOf = (p) => rooms.findIndex(r => r && Array.isArray(r.pts) && r.pts.length >= 3 && inPoly(p[0], p[1], r.pts));
  const ra = roomOf(from), rb = roomOf(to);
  if (ra < 0 || rb < 0 || ra === rb || !links || !links.length) return [];
  // The points: from (0), to (1), then each link's two sides; in one room any two are a straight walk apart.
  const P = [{ p: from, r: ra }, { p: to, r: rb }];
  for (const l of links) P.push({ p: l.pa, r: l.a, l }, { p: l.pb, r: l.b, l });
  const n = P.length, dist = new Array(n).fill(Infinity), prev = new Array(n).fill(-1), done = new Array(n).fill(false);
  const d2 = (u, v) => Math.hypot(P[u].p[0] - P[v].p[0], P[u].p[1] - P[v].p[1]);
  dist[0] = 0;
  for (;;) {
    let u = -1;
    for (let i = 0; i < n; i++) if (!done[i] && (u < 0 || dist[i] < dist[u])) u = i;
    if (u < 0 || dist[u] === Infinity || u === 1) break;
    done[u] = true;
    for (let v = 0; v < n; v++) {
      if (done[v] || v === u) continue;
      // Through a door: its two sides (2 + 2k and 3 + 2k), at its cost; otherwise a walk in the room they share.
      const across = u >= 2 && v >= 2 && P[u].l === P[v].l;
      const w = across ? P[u].l.cost : P[u].r === P[v].r ? d2(u, v) : Infinity;
      if (dist[u] + w < dist[v]) { dist[v] = dist[u] + w; prev[v] = u; }
    }
  }
  if (dist[1] === Infinity) return [];
  const way = [];
  for (let v = prev[1]; v > 0; v = prev[v]) way.unshift(P[v].p.slice());
  return way;
}

/**
 * ctx = {THREE, FURN() (the builders, or null), floors() (the view's floors:
 *        {fl, group, rooms, pieces}), canon(fid), quality() ("low" | "high"),
 *        inPoly(x, y, P) (the house module's: without it, walks are straight),
 *        seats(F) (the seats on that floor, the pieces module's seatSpots: without it, nobody sits),
 *        uiScale() (a wall's scale), walked() (someone named moved a step: the names' layout looks again, at its own
 *        pace, and once more when they stop), and for trails fadeOf(ageS) and colourOf(i) (people_trails.js's)}
 */
export function createTrackedLayer(ctx){
  const { THREE } = ctx;
  const items = new Map();                  // key -> what is drawn for it
  const chips = new Map();                  // a group's chip (names()), by its key: dots on each other, one chip
  const since = new Map();                  // person -> {room, t (null: the room they were in when first seen)}
  let quality = "low", last = null, markerRes = null, tagRes = null, blobRes = null;
  let lastSnap = null, readNew = false;     // the live map's read last synced, and whether this sync brought a new one
  // A soft round shadow on the floor under each person's figure (the furniture's own blob: ctx.blobTex), so they
  // stand on the floor rather than over it, on Low (which casts no shadows) and under the cast shadow on High.
  function blob(){
    if (!ctx.blobTex) return null;
    if (!blobRes) blobRes = { geo: new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2),
      mat: new THREE.MeshBasicMaterial({ map: ctx.blobTex, color: 0x000000, transparent: true, opacity: 0.34, depthWrite: false }) };
    const m = new THREE.Mesh(blobRes.geo, blobRes.mat);
    m.position.y = 0.014; m.renderOrder = 2; m.name = "blob";
    return m;
  }
  // Trails: the ribbons drawn, their one material, and what they were drawn from.
  let trailMeshes = [], trailMat = null, trailSig = null, trailSrc = null;
  const _vp = new THREE.Vector4(), _wp = new THREE.Vector3();

  const floorOf = (fid) => {
    const id = ctx.canon ? ctx.canon(fid) : String(fid);
    return ctx.floors().find(F => F.fl.id === id) || null;
  };
  // Kinds the view leaves out for now (the whole house shows no scanners or
  // tags: the view's labels by zoom level), drawn again as they were when it zooms in.
  let quietKinds = new Set();
  const shown = (I) => !!(I.F && I.F.group.visible) && !quietKinds.has(I.kind);
  // Its name shows: tags' names (and a soft marker's, what places someone as a tag would show it) by the zoom level.
  const named = (I) => !!I.name && shown(I) && !quietKinds.has("beacon");
  function marker(){
    if (!markerRes) {
      markerRes = {
        disc: new THREE.CircleGeometry(0.32, 28).rotateX(-Math.PI / 2),
        dot: new THREE.SphereGeometry(0.1, 16, 12),
        discMat: new THREE.MeshBasicMaterial({ color: MARKER, transparent: true, opacity: 0.32, depthWrite: false }),
        dotMat: new THREE.MeshBasicMaterial({ color: MARKER }),
      };
    }
    const g = new THREE.Group(), d = new THREE.Mesh(markerRes.disc, markerRes.discMat), b = new THREE.Mesh(markerRes.dot, markerRes.dotMat);
    d.position.y = 0.015; d.renderOrder = 2;
    b.position.y = 1.15;
    g.add(d, b);
    // Its disc on their spot and its ball, its name over the ball (where names go: the 3D placer's layoutNames).
    g.userData.size = { w: 0.64, d: 0.64, h: 1.25 };
    g.userData.foot = d; g.userData.ball = { y: 1.15, r: 0.1 };
    return g;
  }
  /** A line from a tag's ring on the floor up to the tag, made once (foot draws it). */
  function stemOf(I, mat){
    if (I.stem) return;
    const geo = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0, 0, 0, 0], 3));
    I.stem = new THREE.Line(geo, mat);
    I.root.add(I.stem);
  }
  function dropStem(I){
    if (!I.stem) return;
    I.root.remove(I.stem);
    I.stem.geometry.dispose();
    I.stem = null;
  }
  // What a tag or a scanner with no look is drawn as, its ring and its stem:
  // plain and unlit (they read the same by day and by night), shared by all.
  function res(){
    if (!tagRes) {
      tagRes = {
        tag: new THREE.SphereGeometry(0.075, 18, 12),
        tagMat: new THREE.MeshBasicMaterial({ color: TAG }),
        box: new THREE.BoxGeometry(0.16, 0.06, 0.1),
        boxMat: new THREE.MeshBasicMaterial({ color: SCANNER }),
        led: new THREE.SphereGeometry(0.014, 10, 8),
        ledMat: new THREE.MeshBasicMaterial({ color: TAG }),
        disc: new THREE.CircleGeometry(1, 40).rotateX(-Math.PI / 2),
        discMat: new THREE.MeshBasicMaterial({ color: TAG, transparent: true, opacity: 0.13, depthWrite: false }),
        rim: new THREE.RingGeometry(0.95, 1, 48).rotateX(-Math.PI / 2),
        rimMat: new THREE.MeshBasicMaterial({ color: TAG, transparent: true, opacity: 0.42, depthWrite: false, side: THREE.DoubleSide, forceSinglePass: true }),
        stemMat: new THREE.LineBasicMaterial({ color: TAG, transparent: true, opacity: 0.55, depthWrite: false }),
      };
    }
    return tagRes;
  }
  function plain(kind){
    const R = res(), g = new THREE.Group();
    if (kind === "scanner") {
      const b = new THREE.Mesh(R.box, R.boxMat), l = new THREE.Mesh(R.led, R.ledMat);
      b.position.y = 0.03; l.position.set(0, 0.03, 0.05);
      g.add(b, l);
      g.userData.size = { w: 0.16, d: 0.1, h: 0.06 };
    } else {
      const b = new THREE.Mesh(R.tag, R.tagMat);
      b.position.y = 0.075;
      g.add(b);
      g.userData.size = { w: 0.15, d: 0.15, h: 0.15 };
    }
    return g;
  }
  function body(w){
    const FURN = ctx.FURN ? ctx.FURN() : null;
    try {
      if (w.kind === "person" && w.figure && FURN && FURN.buildFigure) return { g: FURN.buildFigure(THREE, w.figure, { quality }), own: false };
      if (w.kind !== "person" && w.recipe && FURN && FURN.buildPiece) return { g: FURN.buildPiece(THREE, w.recipe, { quality }), own: false };
    } catch (_) { /* a marker, below */ }
    if (w.kind === "person") return { g: marker(), own: true };
    return { g: plain(w.kind), own: true, plain: true };
  }
  /** A name over a tag: a pill the same size on screen whichever camera
   *  draws it (the 3D view's, or Furnish's plan), always on top. */
  function nameSprite(text){
    const c = document.createElement("canvas"), font = "700 30px system-ui, \"Segoe UI\", Roboto, sans-serif";
    let g = c.getContext("2d");
    g.font = font;
    const tw = Math.ceil(Number(g.measureText(text).width) || text.length * 15);
    c.width = Math.min(640, tw + 36); c.height = 48;
    g = c.getContext("2d");
    g.font = font;                                      // a resized canvas forgets it
    g.beginPath();
    if (g.roundRect) g.roundRect(1, 1, c.width - 2, 46, 23); else g.rect(1, 1, c.width - 2, 46);
    g.fillStyle = "rgba(6,14,9,0.86)"; g.fill();
    g.lineWidth = 2; g.strokeStyle = "rgba(94,234,212,0.55)"; g.stroke();
    g.fillStyle = "#e8f6f0"; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(text, c.width / 2, 25);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false });
    const sp = new THREE.Sprite(mat);
    sp.renderOrder = 32; sp.frustumCulled = false;           // over room names (31) and chips (30): a press on it is the tag's
    sp.center.set(0.5, 0);
    sp.userData.aspect = c.width / c.height;
    sp.userData.px = () => { const h = LABEL_PX * (ctx.uiScale ? ctx.uiScale() : 1); return [h * sp.userData.aspect, h]; };
    sp.onBeforeRender = pxScale(sp);
    return { sp, tex, mat, text };
  }
  /** A sprite drawn sp.userData.px() (or .px: [w, h]) screen px big whichever camera draws it: a wall's scale from the
   *  3D view (ctx.uiScale), 1 elsewhere, in the names' own sizes. */
  function pxScale(sp){
    return (renderer, scene, camera) => {
      renderer.getCurrentViewport(_vp);
      const H = _vp.w / (renderer.getPixelRatio() || 1) || 600;
      let mpp;
      if (camera.isOrthographicCamera) mpp = (camera.top - camera.bottom) / (camera.zoom || 1) / H;
      else { sp.getWorldPosition(_wp); mpp = 2 * Math.tan((camera.fov || 40) * Math.PI / 360) * _wp.distanceTo(camera.position) / H; }
      const px = typeof sp.userData.px === "function" ? sp.userData.px() : sp.userData.px;
      sp.scale.set(px[0] * mpp, px[1] * mpp, 1);
      sp.updateMatrixWorld();
    };
  }
  /** A thin line on the screen (a name's back to its dot, an opened group's leg), drawn under the names. */
  function lineSprite(colour, opacity){
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ color: colour, transparent: true, opacity, depthTest: false, depthWrite: false }));
    sp.renderOrder = 31.9; sp.frustumCulled = false; sp.raycast = () => {};
    sp.userData.px = [1, 1];
    sp.onBeforeRender = pxScale(sp);
    sp.visible = false;
    return sp;
  }
  /** Line sp from (sx, sy) to (ex, ey), px from its anchor's spot on the screen (y down): a quad as long as the line
   *  and `thick` px wide, turned to it about the anchor (SpriteMaterial.rotation) and set off it by its centre. */
  function lineTo(sp, seg, thick){
    const sx = seg[0], sy = -seg[1], ex = seg[2], ey = -seg[3], L = Math.hypot(ex - sx, ey - sy);
    if (!(L > 0.5)) { sp.visible = false; return; }
    const dx = (ex - sx) / L, dy = (ey - sy) / L;
    sp.material.rotation = Math.atan2(dy, dx);
    sp.center.set(-(sx * dx + sy * dy) / L, 0.5 - (sy * dx - sx * dy) / thick);
    sp.userData.px = [L, thick];
    sp.visible = true;
  }
  /** A round mark on the screen, r px: an opened group's member where it stands round its chip (a dot in its colour),
   *  or a group's chip (n: how many; open: a dark ring with them round it), as the flat maps draw them
   *  (marker_groups.js chipSVG). Its texture at twice the size it shows, for a sharp edge. */
  function roundSprite(r, colour, n = 0, open = false){
    const k = 2, halo = n ? r * 6 / 11 * 0.9 : 0, R = r + halo, c = document.createElement("canvas");
    c.width = c.height = Math.max(4, Math.ceil(2 * R * k) + 2);
    const g = c.getContext("2d"), m = c.width / 2;
    const disc = (rad, fill, stroke, a) => {
      g.globalAlpha = a; g.beginPath(); g.arc(m, m, rad * k, 0, Math.PI * 2);
      if (fill) { g.fillStyle = fill; g.fill(); }
      if (stroke) { g.lineWidth = 1.5 * k; g.strokeStyle = stroke; g.stroke(); }
    };
    if (!n) disc(r - 0.75, colour, "#071008", 0.95);
    else if (open) disc(r - 0.75, "#071008", colour, 0.95);
    else { disc(R, colour, null, 0.16); disc(r - 0.75, colour, "#071008", 0.97); }
    if (n) {
      g.globalAlpha = 1; g.fillStyle = open ? colour : "#071008"; g.textAlign = "center"; g.textBaseline = "middle";
      g.font = `800 ${Math.round(r * 1.2 * k)}px system-ui, sans-serif`;
      g.fillText(String(n), m, m + k);
    }
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false }));
    sp.renderOrder = 32; sp.frustumCulled = false; sp.raycast = () => {};
    sp.userData.px = [c.width / k, c.width / k];
    sp.onBeforeRender = pxScale(sp);
    return { sp, tex, r, R: c.width / k / 2 };
  }
  const dropSprite = (sp) => { if (!sp) return; if (sp.parent) sp.parent.remove(sp); if (sp.material.map) sp.material.map.dispose(); sp.material.dispose(); };
  /** sp at (x, y) px from its anchor's spot on the screen (y down): its middle there. */
  function offsetTo(sp, x, y){
    const px = typeof sp.userData.px === "function" ? sp.userData.px() : sp.userData.px;
    sp.center.set(0.5 - x / px[0], 0.5 + y / px[1]);
  }
  /** The width a name's pill would be for these words (px), as nameSprite makes it, at a wall's scale. */
  function pillWidth(text){
    const c = document.createElement("canvas"), g = c.getContext("2d");
    g.font = "700 30px system-ui, \"Segoe UI\", Roboto, sans-serif";
    const tw = Math.ceil(Number(g.measureText(text).width) || text.length * 15);
    return LABEL_PX * (ctx.uiScale ? ctx.uiScale() : 1) * Math.min(640, tw + 36) / 48;
  }
  /** Someone known only by their room: their figure (or marker) see-through,
   *  on materials of its own (the shared ones stay as they are). */
  function dim(B){
    B.dimMats = [];
    B.g.traverse((o) => {
      if (!o.isMesh || !o.material) return;
      const one = (m) => { const c = m.clone(); c.transparent = true; c.opacity = (m.opacity ?? 1) * ROOM_ONLY_OPACITY; c.depthWrite = false; B.dimMats.push(c); return c; };
      o.material = Array.isArray(o.material) ? o.material.map(one) : one(o.material);
    });
  }
  function dropBody(I){
    if (!I.body) return;
    I.root.remove(I.body.g);
    for (const m of I.body.dimMats || []) m.dispose();
    if (!I.body.own) { const FURN = ctx.FURN ? ctx.FURN() : null; try { if (FURN && FURN.disposePiece) FURN.disposePiece(I.body.g); } catch (_) { /* best effort */ } }
    I.body = null;
  }
  function dropName(I){
    if (!I.name) return;
    I.root.remove(I.name.sp);
    I.name.tex.dispose(); I.name.mat.dispose();
    I.name = null;
    dropSprite(I.line); dropSprite(I.leg); if (I.ring) dropSprite(I.ring.sp);
    I.line = null; I.leg = null; I.ring = null; I.nameAt = null; I.grouped = false;
    for (const C of [...chips.values()]) if (C.host === I) dropChip(C);
  }
  function dropChip(C){
    dropSprite(C.round.sp); dropSprite(C.line); if (C.label) { dropSprite(C.label.sp); C.label.tex.dispose(); }
    chips.delete(C.key);
  }
  /** Its name (and its line back to it, its spot round an opened group's chip) as laid out last (I.nameAt: its pill's
   *  middle, px from where it hangs; unset, over it), shown unless its group's chip is closed or names are left out. */
  function showName(I){
    if (!I.name) return;
    const on = !quietKinds.has("beacon") && !I.grouped, px = I.name.sp.userData.px();
    offsetTo(I.name.sp, ...(I.nameAt || [0, -px[1] / 2]));
    I.name.sp.visible = on;
    if (I.line) I.line.visible = on && !!I.lineSeg;
    if (I.leg) I.leg.visible = on && !!I.ringAt;
    if (I.ring) I.ring.sp.visible = on && !!I.ringAt;
  }
  function showChip(C){
    const on = !quietKinds.has("beacon");
    C.round.sp.visible = on;
    C.line.visible = on && !!C.lineSeg;
    if (C.label) C.label.sp.visible = on;
  }
  /** Where its name hangs from (m over its root), with what is set off from there: its line, its spot round an opened
   *  chip, the chip it holds. */
  function hangAt(I, y){
    for (const sp of [I.name && I.name.sp, I.line, I.leg, I.ring && I.ring.sp]) if (sp) sp.position.set(0, y, 0);
    for (const C of chips.values()) if (C.host === I) for (const sp of [C.round.sp, C.line, C.label && C.label.sp]) if (sp) sp.position.set(0, y, 0);
  }
  const rel = (s, a) => [s[0] - a[0], s[1] - a[1], s[2] - a[0], s[3] - a[1]];
  /** Where each name goes, from the placer (the 3D placer's layoutNames: marker_groups.js layoutMarks' {dots,
   *  chips, labels} in the view's px; null: each over its own dot, no chips), at: each one's top on the screen then
   *  (Map key -> [x, y]), toggle(key): a tap on a chip. Each name is set off from where it hangs by as many px, its
   *  line back to its dot with it; the members of a closed chip show only the chip and its words, an opened one's each
   *  its dot round it with a line to its own spot. True when anything moved. */
  function lay(L, at, toggle){
    const labelOf = new Map(), chipWords = new Map(), ringOf = new Map(), chipOf = new Map();
    if (L) {
      for (const l of L.labels) (l.kind === "chip" ? chipWords : labelOf).set(l.key, l);
      for (const d of L.dots) if (d.leg) ringOf.set(d.key, d);
      for (const c of L.chips) for (const m of c.ms) chipOf.set(m.key, c);
    }
    const k = ctx.uiScale ? ctx.uiScale() : 1, thick = 1.5 * k;
    let moved = false;
    for (const I of items.values()) {
      if (!I.name) continue;
      const a = L && at ? at.get(I.key) : null, l = a && labelOf.get(I.key), d = a && ringOf.get(I.key), c = a && chipOf.get(I.key);
      const was = JSON.stringify([I.nameAt, I.lineSeg, I.grouped, I.ringAt]), seen0 = I.name.sp.visible;
      I.nameAt = l ? [l.x - a[0], l.y - a[1]] : null;
      I.lineSeg = l && l.leader ? rel(l.leader, a) : null;
      I.grouped = !!(c && !c.open && !l);
      I.ringAt = d ? { x: d.x - a[0], y: d.y - a[1], r: d.r, leg: rel(d.leg, a) } : null;
      if (I.lineSeg && !I.line) { I.line = lineSprite(I.colour || TAG, 0.7); I.root.add(I.line); }
      if (I.line && I.lineSeg) lineTo(I.line, I.lineSeg, thick);
      if (I.ringAt) {
        if (I.ring && Math.abs(I.ring.r - d.r) > 0.5) { dropSprite(I.ring.sp); I.ring = null; }
        if (!I.ring) { I.ring = roundSprite(d.r, I.colour || TAG); I.root.add(I.ring.sp); }
        if (!I.leg) { I.leg = lineSprite(I.colour || TAG, 0.55); I.root.add(I.leg); }
        offsetTo(I.ring.sp, I.ringAt.x, I.ringAt.y);
        lineTo(I.leg, I.ringAt.leg, thick);
      }
      hangAt(I, I.name.sp.position.y);
      showName(I);
      // Moved where it shows (or showed): a name left out, or on a floor hidden, draws nothing.
      if ((seen0 || I.name.sp.visible) && shown(I) && JSON.stringify([I.nameAt, I.lineSeg, I.grouped, I.ringAt]) !== was) moved = true;
    }
    const seen = new Set();
    for (const c of L ? L.chips : []) {
      const host = items.get(c.ms[0].key), a = at && at.get(c.ms[0].key);
      if (!host || !host.name || !a) continue;
      let C = chips.get(c.key);
      if (C && (C.host !== host || C.n !== c.n || C.open !== c.open || Math.abs(C.round.r - c.r) > 0.5)) { dropChip(C); C = null; }
      if (!C) {
        C = { key: c.key, host, n: c.n, open: c.open, round: roundSprite(c.r, host.colour || TAG, c.n, c.open), line: lineSprite(host.colour || TAG, 0.7), label: null };
        host.root.add(C.round.sp, C.line);
        chips.set(c.key, C);
        moved = true;
      }
      C.toggle = toggle; C.names = c.ms.map(m => m.label).filter(Boolean);
      const xy = [c.x - a[0], c.y - a[1]], w = chipWords.get(c.key);
      if (JSON.stringify([C.xy, C.labelAt, w ? w.text : null]) !== JSON.stringify([xy, w ? [w.x - a[0], w.y - a[1]] : null, C.label ? C.label.text : null])) moved = true;
      C.xy = xy;
      offsetTo(C.round.sp, ...xy);
      if (w) {
        if (!C.label || C.label.text !== w.text) { if (C.label) { dropSprite(C.label.sp); C.label.tex.dispose(); } C.label = nameSprite(w.text); host.root.add(C.label.sp); }
        C.labelAt = [w.x - a[0], w.y - a[1]];
        offsetTo(C.label.sp, ...C.labelAt);
        C.lineSeg = w.leader ? rel(w.leader, a) : null;
        if (C.lineSeg) lineTo(C.line, C.lineSeg, thick);
      } else {
        if (C.label) { dropSprite(C.label.sp); C.label.tex.dispose(); C.label = null; }
        C.labelAt = null; C.lineSeg = null;
      }
      hangAt(host, host.name.sp.position.y);
      showChip(C);
      seen.add(c.key);
    }
    for (const C of [...chips.values()]) if (!seen.has(C.key)) { if (C.round.sp.visible && shown(C.host)) moved = true; dropChip(C); }
    return moved;
  }
  function drop(key){
    const I = items.get(key);
    if (!I) return;
    if (I.root.parent) I.root.parent.remove(I.root);
    dropBody(I); dropName(I);
    if (I.stem) I.stem.geometry.dispose();
    items.delete(key);
  }
  function place(I, w, F){
    const S = I.body && I.body.g.userData && I.body.g.userData.size, h = S ? S.h * I.body.g.scale.y : 0;
    const y = F.fl.elev + Math.max(0, w.centre ? w.z - h / 2 : w.z);
    I.to.set(w.x, y, w.y);
    const far = I.F !== F || I.at.distanceTo(I.to) > JUMP_M || !I.placed;
    if (I.F !== F) { if (I.root.parent) I.root.parent.remove(I.root); F.group.add(I.root); I.F = F; }
    const was = I.walking;
    // Reduced motion (ctx.still: the OS asks for it): placed where they are, as from afar: no walk, no sitting down,
    // no idle moment.
    const jump = far || !!(ctx.still && ctx.still());
    if (jump) { I.at.copy(I.to); I.walking = false; I.placed = true; I.way = []; }
    else I.walking = I.at.distanceTo(I.to) > 0.02;
    if (I.walking && !was) I.walked = 0;                      // a new walk starts from standing
    // No longer a lifelike figure (changed on its card, or gone): on its feet, no seat, no moment.
    if (!lifelike(I) && (I.seat || I.mode !== "stand" || I.idle)) {
      I.seat = null; I.mode = "stand"; I.sitK = 0; I.idle = null; I.seatDue = false; I.idleDue = false;
    }
    // Seated (or on the way to a seat), placed near it still: they stay, while the seat is still there. Placed further
    // off, or the seat moved or gone: they get up first (tick), and keep getting up through every update meanwhile.
    if (I.seat) {
      const there = seatThere(I);
      if (jump) { I.seat = null; I.mode = "stand"; I.sitK = 0; }
      else if (there && Math.hypot(I.to.x - I.seat.x, I.to.z - I.seat.wz) <= SIT_KEEP_M) I.walking = I.mode === "toSeat";
      else if (I.mode === "toSeat") { I.seat = null; I.mode = "stand"; }
      else if (I.mode !== "rising") { I.mode = "rising"; I.modeAt = null; I.walking = false; }
      else I.walking = false;
    }
    if (I.walking || jump) { I.stillReads = 0; I.idle = null; I.noSeat = false; I.seatDue = false; I.idleDue = false; }
    else if (I.kind === "person" && !I.seat && readNew) {
      // Placed where they stand again by a new read of the live map: a seat looked for once they have stood a while,
      // an idle moment now and then (High). A view update with the same read counts for nothing.
      I.stillReads = (I.stillReads || 0) + 1;
      if (I.stillReads >= SIT_AFTER_READS && !I.noSeat) I.seatDue = true;
      if (quality === "high" && I.stillReads % IDLE_EVERY_READS === (hashOf(I.key) % IDLE_EVERY_READS)) I.idleDue = true;
    }
    // Someone walking into another room goes through a door, not the wall (doorRoute), worked out
    // again only when where they are going moved.
    if (I.walking && I.kind === "person" && I.mode !== "toSeat" && (!I.wayTo || I.wayTo.distanceTo(I.to) > 0.05)) {
      I.wayTo = I.to.clone();
      const pts = ctx.inPoly ? doorRoute(F.rooms || [], linksOf(F), [I.at.x, I.at.z], [I.to.x, I.to.z], ctx.inPoly) : [];
      I.way = pts.map(p => new THREE.Vector3(p[0], I.to.y, p[1]));
    } else if (!I.walking) { I.way = []; I.wayTo = null; }
    // A tag's ring lies on its floor and its stem stands on it; its name is
    // over it (the root is at the tag, its floor below it).
    I.down = F.fl.elev - y;
    foot(I);
    if (I.name) hangAt(I, h + 0.06);
    pose(I, 0);
  }
  /** A tag's ring on its floor and its stem up to the tag. */
  function foot(I){
    if (!I.halo) return;
    const y = I.down + 0.02;
    I.halo.position.set(0, y, 0);
    if (!I.stem) return;
    const a = I.stem.geometry.attributes.position;
    a.setXYZ(0, 0, y, 0); a.setXYZ(1, 0, 0, 0); a.needsUpdate = true;
    I.stem.geometry.computeBoundingSphere();
  }
  function pose(I, t){
    I.root.position.copy(I.at);
    I.root.rotation.y = I.yaw;
    if (I.kind === "person" && I.body) {
      // A lifelike figure walks on its legs (the builders' poseFigure): a step as long as its stride, so its feet do
      // not slide, easing out of standing over its first steps and back into it over its last.
      const FURN = !I.body.own && ctx.FURN ? ctx.FURN() : null, stride = FURN && FURN.figureStride ? FURN.figureStride(I.body.g) : 0;
      if (stride > 0) {
        // Sitting down, seated or getting up (I.sitK), or an idle moment (I.idle), when not on the move.
        if (I.seat && I.mode !== "toSeat" && FURN.poseFigureSit) { FURN.poseFigureSit(I.body.g, I.seat.h, I.sitK); return; }
        if (!I.walking && I.idle && FURN.poseFigureIdle) { FURN.poseFigureIdle(I.body.g, I.idle.kind, I.idle.p); return; }
        const k = I.walking ? Math.min(1, I.walked / WALK_EASE_M, wayLeft(I) / WALK_EASE_M) : 0;
        FURN.poseFigure(I.body.g, 2 * Math.PI * I.walked / stride, k);
        return;
      }
      // A simple figure: a step's bob and sway while moving; still otherwise.
      const s = t / 1000, step = I.walking ? Math.abs(Math.sin(Math.PI * 1.9 * s)) : 0;
      I.body.g.position.y = 0.035 * step;
      I.body.g.rotation.z = I.walking ? 0.05 * Math.sin(Math.PI * 1.9 * s) : 0;
    }
  }
  /** Its name's pill (w.name), made again only when the words change; someone known only by their room, dimmed as
   *  they are. Where it stands beside its dot is the placer's (the 3D placer's layoutNames: names()). */
  function dressName(I, w){
    // The robot vacuum's clean so far rides in its name's pill ("Robot vacuum · 42 %"), sized for a wall as names are.
    const label = w.badge ? `${w.name} · ${w.badge}` : w.name;
    if (!I.name || I.name.text !== label) {
      const at = I.name ? I.nameAt : null;
      dropName(I);
      I.name = nameSprite(label);
      I.root.add(I.name.sp);
      I.nameAt = at;                                          // where it stood, until the placer looks again
    }
    I.name.mat.opacity = w.dim ? ROOM_ONLY_OPACITY : 1;
    I.colour = I.kind === "person" ? MARKER : TAG;
    showName(I);
  }
  /** A tag's ring and stem, made once; its ring as wide as its spot is unsure. Its name over it. */
  function dressTag(I, w){
    const R = res();
    if (!I.halo) {
      I.halo = new THREE.Group();
      const disc = new THREE.Mesh(R.disc, R.discMat), rim = new THREE.Mesh(R.rim, R.rimMat);
      disc.renderOrder = 2; rim.renderOrder = 2;
      I.halo.add(disc, rim);
      I.root.add(I.halo);
      stemOf(I, R.stemMat);
    }
    I.halo.scale.set(w.halo, 1, w.halo);
    dressName(I, w);
  }
  function dropTrails(){
    for (const m of trailMeshes) { if (m.parent) m.parent.remove(m); m.geometry.dispose(); }
    trailMeshes = [];
  }
  /** One run ({floor_id, pts}) as a flat ribbon on floor F, its colour fading by age. */
  function ribbon(run, F, colour, nowS){
    const c = new THREE.Color(colour), y = F.fl.elev + TRAIL_LIFT, pos = [], col = [];
    const P = run.pts;
    for (let i = 1; i < P.length; i++) {
      const a = P[i - 1], b = P[i], len = Math.hypot(b.x - a.x, b.y - a.y);
      if (len < 1e-3) continue;
      const nx = -(b.y - a.y) / len * RIBBON_M / 2, ny = (b.x - a.x) / len * RIBBON_M / 2;
      const fa = ctx.fadeOf(nowS - a.ts), fb = ctx.fadeOf(nowS - b.ts);
      for (const [x, z, f] of [[a.x + nx, a.y + ny, fa], [a.x - nx, a.y - ny, fa], [b.x + nx, b.y + ny, fb],
                               [b.x + nx, b.y + ny, fb], [a.x - nx, a.y - ny, fa], [b.x - nx, b.y - ny, fb]]) {
        pos.push(x, y, z); col.push(c.r, c.g, c.b, f);
      }
    }
    if (!pos.length) return null;
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.Float32BufferAttribute(col, 4));
    if (!trailMat) trailMat = new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, side: THREE.DoubleSide, forceSinglePass: true });
    const m = new THREE.Mesh(geo, trailMat);
    m.renderOrder = 1; m.name = "trail"; m.userData.trail = true;
    return m;
  }
  /** The trails of what is drawn (trails: people_trails.js trailsOf, or null:
   *  off). Drawn again only when they, who has one, or the floors changed. */
  function syncTrails(want, trails, rebuilt){
    if (!trails || !ctx.fadeOf || !ctx.colourOf) {
      const had = trailMeshes.length > 0;
      dropTrails(); trailSig = null; trailSrc = null;
      return had;
    }
    const owners = trailOwners(want).filter(o => trails.has(o.thing));
    const sig = owners.map(o => o.key + "=" + o.thing).join("|");
    if (!rebuilt && trails === trailSrc && sig === trailSig) return false;
    dropTrails(); trailSig = sig; trailSrc = trails;
    const nowS = Date.now() / 1000;
    owners.forEach((o, i) => {
      const colour = ctx.colourOf(i);
      for (const run of trails.get(o.thing)) {
        const F = floorOf(run.floor_id);
        const m = F ? ribbon(run, F, colour, nowS) : null;
        if (!m) continue;
        m.userData.owner = o.key; m.userData.floor = F.fl.id;
        F.group.add(m); trailMeshes.push(m);
      }
    });
    return true;
  }
  const drawnKey = (I) => I.to.toArray().join() + (I.F && I.F.fl.id) + (I.name ? I.name.text : "") + (I.halo ? I.halo.scale.x : "");
  // Each floor's ways from room to room (doorLinks), worked out once per floor as built (a floor built again is a new F).
  const links = new WeakMap();
  function linksOf(F){
    if (!links.has(F)) links.set(F, ctx.inPoly ? doorLinks(F.rooms || [], (F.pieces || []).map(P => P.pc).filter(Boolean), ctx.inPoly) : []);
    return links.get(F);
  }
  const hashOf = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; };
  const lifelike = (I) => I.kind === "person" && !!I.F && !!I.body && !I.body.own && !!(I.body.g.userData && I.body.g.userData.parts && I.body.g.userData.parts.joints);
  /** Someone lifelike not walking, on the clock (t: ms): getting up, sitting down, finding a seat, an idle moment. */
  function still(I, t){
    if (I.mode === "rising" || I.mode === "sitting") {
      if (I.modeAt === null) I.modeAt = t;
      const k = Math.min(1, (t - I.modeAt) / SIT_MS);
      if (I.mode === "sitting") {
        // Turning to face the seat's front as they sit.
        const want = Math.atan2(I.seat.fx, I.seat.fz), dy = Math.atan2(Math.sin(want - I.yaw), Math.cos(want - I.yaw));
        I.yaw += dy * Math.min(1, k * 2.5);
        I.sitK = k;
        if (k >= 1) { I.mode = "seated"; I.yaw = want; }
      } else {
        I.sitK = 1 - k;
        if (k >= 1) {
          // Up: on to where they were placed, through the doors (place's way, worked out again).
          I.seat = null; I.mode = "stand"; I.sitK = 0; I.stillReads = 0; I.wayTo = null;
          if (I.at.distanceTo(I.to) > 0.02) { I.walking = true; I.walked = 0; place(I, { x: I.to.x, y: I.to.z, z: Math.max(0, I.to.y - I.F.fl.elev) }, I.F); }
        }
      }
      pose(I, t);
      return;
    }
    if (I.mode === "seated") return;
    if (I.seatDue) {
      I.seatDue = false;
      const seat = seatNear(I);
      if (seat) { I.seat = seat; I.mode = "toSeat"; I.walking = true; I.walked = 0; I.idle = null; I.idleDue = false; return; }
      I.noSeat = true;                                         // none near: not looked for again until they move
    }
    if (I.idleDue && !I.idle) {
      I.idleDue = false;
      I.idleN = (I.idleN || 0) + 1;
      I.idle = { kind: IDLE_KINDS[(hashOf(I.key) + I.idleN) % IDLE_KINDS.length], t0: t, p: 0 };
    }
    if (I.idle) {
      I.idle.p = Math.min(1, (t - I.idle.t0) / IDLE_MS);
      pose(I, t);
      if (I.idle.p >= 1) { I.idle = null; pose(I, t); }
    }
  }
  /** The nearest free seat on their floor within SIT_REACH_M (ctx.seats), in the floor's world frame, or null. */
  function seatNear(I){
    const list = ctx.seats ? ctx.seats(I.F) || [] : [];
    const taken = new Set([...items.values()].filter(J => J !== I && J.seat && J.F === I.F).map(J => J.seat.key));
    // Only a seat in the room they stand in: never one through a wall.
    const rooms = (I.F && I.F.rooms) || [], roomOf = (x, y) => (ctx.inPoly ? rooms.findIndex(r => r && Array.isArray(r.pts) && r.pts.length >= 3 && ctx.inPoly(x, y, r.pts)) : -1);
    const mine = roomOf(I.at.x, I.at.z);
    let best = null, bd = SIT_REACH_M;
    for (const s of list) {
      const d = Math.hypot(s.x - I.at.x, s.y - I.at.z);
      if (d <= bd && !taken.has(s.key) && roomOf(s.x, s.y) === mine) { best = s; bd = d; }
    }
    return best ? { key: best.key, x: best.x, wz: best.y, fx: best.fx, fz: best.fy, h: best.z } : null;
  }
  /** Is the seat someone has still where it was (the piece not moved, turned or deleted)? */
  function seatThere(I){
    const list = ctx.seats && I.F ? ctx.seats(I.F) || [] : [];
    return list.some(s => s.key === I.seat.key && Math.hypot(s.x - I.seat.x, s.y - I.seat.wz) < 0.05 && Math.abs(s.fx - I.seat.fx) < 1e-3 && Math.abs(s.fy - I.seat.fz) < 1e-3);
  }
  /** How far someone still has to walk: through the doors on their way, then to where they are going. */
  function wayLeft(I){
    let d = 0, from = I.at;
    for (const p of I.way || []) { d += from.distanceTo(p); from = p; }
    return d + from.distanceTo(I.to);
  }

  return {
    /** d = {model, looks (the 3D file's devices), figures, snapshot (the live
     *  snapshot, only while a layer that needs it is on), states, people
     *  (Show people on), tags (Show tags & scanners on)}; rebuilt: the
     *  floors were made afresh. True when anything drawn changed. */
    sync(d, rebuilt = false){
      quality = ctx.quality() === "high" ? "high" : "low";
      readNew = !!(d && d.snapshot) && d.snapshot !== lastSnap;
      lastSnap = d ? d.snapshot || null : null;
      const want = wantedOf(d || {}), keys = new Set(want.map(w => w.key));
      let changed = false;
      for (const k of [...items.keys()]) if (!keys.has(k)) { drop(k); changed = true; }
      for (const w of want) {
        const F = floorOf(w.floor_id);
        if (!F) { if (items.has(w.key)) { drop(w.key); changed = true; } continue; }
        let I = items.get(w.key);
        if (!I) {
          I = { key: w.key, kind: w.kind, root: new THREE.Group(), body: null, look: null, F: null, at: new THREE.Vector3(), to: new THREE.Vector3(),
                yaw: 0, walking: false, walked: 0, placed: false, halo: null, stem: null, name: null, card: null, down: 0,
                line: null, leg: null, ring: null, nameAt: null, lineSeg: null, ringAt: null, grouped: false, colour: null,
                way: [], wayTo: null, mode: "stand", seat: null, sitK: 0, modeAt: null, stillReads: 0, idle: null, noSeat: false, seatDue: false, idleDue: false };
          I.root.name = "tracked:" + w.key; I.root.visible = !quietKinds.has(w.kind); items.set(w.key, I); changed = true;
        }
        if (rebuilt) { I.F = null; if (I.root.parent) I.root.parent.remove(I.root); }
        const look = JSON.stringify([w.recipe || null, w.figure || null, quality, !!w.dim]);
        if (look !== I.look) {
          dropBody(I);
          I.body = body(w);
          const S = I.body.g.userData && I.body.g.userData.size;
          if (S && SHOWN_M[w.kind]) I.body.g.scale.setScalar(Math.max(1, SHOWN_M[w.kind] / Math.max(S.w, S.d, S.h, 1e-3)));
          if (w.dim) dim(I.body);
          I.body.g.traverse((o) => { if (o.isMesh) { o.castShadow = quality === "high" && !I.body.plain && !w.dim; o.receiveShadow = false; } });
          I.root.add(I.body.g);
          // Under a figure (not the soft marker, which is its own disc): its shadow, as wide as it is.
          if (I.blob) { I.root.remove(I.blob); I.blob = null; }
          if (w.kind === "person" && !I.body.own && S && (I.blob = blob())) { I.blob.scale.set(S.w * 1.25, 1, S.w * 1.05); I.root.add(I.blob); }
          I.look = look; I.marker = I.body.own && w.kind === "person"; I.plain = !!I.body.plain; I.dim = !!w.dim;
          changed = true;
        }
        const before = drawnKey(I);
        if (w.kind === "beacon") dressTag(I, w);
        else if (w.name && I.marker) dressName(I, w);
        else if (I.name || I.stem) { dropName(I); dropStem(I); }
        I.pinned = !!w.pinned;
        I.room = w.kind === "person" ? (w.person && w.person.at ? w.person.at.room || "" : "") : w.room || "";
        if (w.kind === "person" && w.person) {
          // Who, where and since when: the room they are in, as first seen or as it changed.
          const room = w.person.at ? w.person.at.room || "" : "", was = since.get(w.key);
          if (!was) since.set(w.key, { room, t: null });
          else if (was.room !== room) since.set(w.key, { room, t: Date.now() });
          w.card = personCard(w.person, ((d && d.states) || {})[w.key], since.get(w.key).t);
        }
        I.card = w.card || null;
        place(I, w, F);
        if (before !== drawnKey(I)) changed = true;
        if (lifelike(I) && (I.seatDue || I.idleDue)) changed = true;   // a seat to look for, a moment to start: the view's clock runs
      }
      if (syncTrails(want, (d && d.trails) || null, rebuilt)) changed = true;
      return changed;
    },
    /** Leave out these kinds ("scanner", "beacon", "person") for now, or none;
     *  true when what shows changed. Nothing is built or dropped. */
    hideKinds(kinds){
      const next = new Set(kinds || []);
      if (next.size === quietKinds.size && [...next].every(k => quietKinds.has(k))) return false;
      quietKinds = next;
      for (const I of items.values()) {
        I.root.visible = !quietKinds.has(I.kind);
        // A name is a tag's (or what places someone, as a tag would show it): left out where tags are, with its chip.
        showName(I);
      }
      for (const C of chips.values()) showChip(C);
      return true;
    },
    /** The live clock (t: performance.now()): whoever walks, a step on. */
    tick(t){
      for (const I of items.values()) if (!I.walking && lifelike(I)) still(I, t);
      const now = [...items.values()].filter(I => I.walking);
      if (!now.length) { last = null; return; }
      const dt = last === null ? 0 : Math.min(0.25, Math.max(0, (t - last) / 1000));
      last = t;
      let stepped = false;                                    // one named moved: the names are looked at again (the placer's own pace)
      for (const I of now) {
        // To a seat (still), or through each door on the way first (place: I.way), then to where they are going.
        while (I.way && I.way.length && I.at.distanceTo(I.way[0]) < 0.02) I.way.shift();
        const seatGo = I.mode === "toSeat" && I.seat ? new THREE.Vector3(I.seat.x, I.at.y, I.seat.wz) : null;
        const goal = seatGo || (I.way && I.way.length ? I.way[0] : I.to);
        const dx = goal.x - I.at.x, dy = goal.y - I.at.y, dz = goal.z - I.at.z, d = Math.hypot(dx, dy, dz), stepM = WALK_SPEED * dt;
        if (Math.hypot(dx, dz) > 0.01) {
          // Faces where it goes (+z is its front); a lifelike figure turns to it rather than snapping round.
          const want = Math.atan2(dx, dz);
          if (I.body && I.body.g.userData && I.body.g.userData.parts && I.body.g.userData.parts.joints && dt > 0) {
            const d = Math.atan2(Math.sin(want - I.yaw), Math.cos(want - I.yaw)), step = TURN_RAD_S * dt;
            I.yaw = Math.abs(d) <= step ? want : I.yaw + Math.sign(d) * step;
          } else I.yaw = want;
        }
        if (seatGo && (d <= stepM || d < 0.02)) { I.at.copy(seatGo); I.walking = false; I.mode = "sitting"; I.modeAt = t; I.sitK = 0; }
        else if (goal !== I.to && d <= stepM) { I.at.copy(goal); I.walked += d; I.way.shift(); }
        else if (d <= stepM || d < 0.02) { I.at.copy(I.to); I.walking = false; I.way = []; I.wayTo = null; }
        else { I.at.set(I.at.x + dx / d * stepM, I.at.y + dy / d * stepM, I.at.z + dz / d * stepM); I.walked += stepM; }
        if (I.name) stepped = true;
        pose(I, t);
      }
      if (stepped && ctx.walked) ctx.walked();
    },
    /** How often to draw while someone walks on a floor that shows (ms), or 0. */
    rate(){
      for (const I of items.values()) {
        if (!shown(I)) continue;
        if (I.walking || I.mode === "sitting" || I.mode === "rising" || I.idle || (lifelike(I) && (I.seatDue || I.idleDue))) return WALK_MS[quality];
      }
      return 0;
    },
    /** Is a name drawn at all (a tag's, a soft marker's)? */
    get tagCount(){ let n = 0; for (const I of items.values()) if (I.name && I.F) n++; return n; },
    /** The names drawn, for the placer (the 3D placer's layoutNames, by every map's rule): {k (a wall's
     *  scale), items: [{key, at (world: its dot's middle: a tag, a soft marker's ball), top (world: where its name
     *  hangs from, over it), rad (m: its dot's radius), w, h (px: its pill), text}], widthOf(text) (a pill's width),
     *  lay(layout, at, toggle) (where each goes: lay)}. None while names are left out (the whole house). */
    names(){
      const out = [];
      for (const I of items.values()) {
        if (!named(I)) continue;
        I.root.updateMatrixWorld();
        const U = I.body && I.body.g.userData, S = U && U.size, sc = I.body ? I.body.g.scale.y : 1, ball = U && U.ball;
        const cy = ball ? ball.y * sc : (S ? S.h * sc : 0) / 2;
        const rad = ball ? ball.r * sc : Math.max(0.05, (S ? Math.max(S.w, S.d, S.h) : 0.15) * sc / 2);
        const px = I.name.sp.userData.px();
        out.push({ key: I.key, at: new THREE.Vector3(0, cy, 0).applyMatrix4(I.root.matrixWorld),
                   top: new THREE.Vector3(0, I.name.sp.position.y, 0).applyMatrix4(I.root.matrixWorld),
                   rad, w: px[0], h: px[1] * 46 / 48, text: I.name.text });
      }
      return { k: ctx.uiScale ? ctx.uiScale() : 1, items: out, widthOf: pillWidth, lay };
    },
    /** The words showing: the names of tags and soft markers, a group's chip and its words, an opened group's
     *  members round it (name: true, all of them: the placer's own; dot: true, a chip or a member's dot, a marker
     *  standing where they are, not a name). */
    texts(){
      const out = [];
      for (const I of items.values()) {
        if (!named(I) || !I.name.sp.visible) continue;
        out.push({ sprite: I.name.sp, tw: 1, th: 46 / 48, owner: I.key, id: `tag ${I.name.text}`, name: true });
        if (I.ring && I.ring.sp.visible) out.push({ sprite: I.ring.sp, tw: 1, th: 1, owner: I.key, id: `dot ${I.name.text}`, name: true, dot: true });
      }
      for (const C of chips.values()) {
        if (!C.round.sp.visible) continue;
        out.push({ sprite: C.round.sp, tw: C.round.r / C.round.R, th: C.round.r / C.round.R, owner: C.host.key, id: `group ${C.key}`, name: true, dot: true });
        if (C.label && C.label.sp.visible) out.push({ sprite: C.label.sp, tw: 1, th: 46 / 48, owner: C.host.key, id: `group ${C.label.text}`, name: true });
      }
      return out;
    },
    /** The tags, scanners and people on floors that show, for a tap: {key,
     *  kind ("tag" | "scanner" | "person" | "group"), at (world: the middle of
     *  what is drawn; a group's chip, null), pts (a person: more of them, feet
     *  to head), live() (a person: where they are now, as they walk), name
     *  (world: where its name hangs from, or null), boxes ([[x0, y0, x1, y1]]
     *  px from there on the screen: its pill, its dot round an opened chip; a
     *  group's chip and its words), nameAt ([x, y] px from there: its pill's
     *  bottom middle), label, card: {title, lines}, toggle() (a group: open or
     *  close it)}. */
    pickable(){
      const out = [];
      for (const I of items.values()) {
        if (!shown(I) || !I.card) continue;
        const S = I.body && I.body.g.userData && I.body.g.userData.size, h = S ? S.h * I.body.g.scale.y : 0;
        I.root.updateMatrixWorld();
        const at = new THREE.Vector3(0, h / 2, 0).applyMatrix4(I.root.matrixWorld);
        // A press anywhere on its name is its own (names show over everything), and on its dot round an opened chip.
        const on = named(I) && I.name.sp.visible, px = on ? I.name.sp.userData.px() : null, c = on ? I.nameAt || [0, -px[1] / 2] : null;
        const name = on ? new THREE.Vector3(0, I.name.sp.position.y, 0).applyMatrix4(I.root.matrixWorld) : null;
        const boxes = on ? [[c[0] - px[0] / 2, c[1] - px[1] * 23 / 48, c[0] + px[0] / 2, c[1] + px[1] * 23 / 48]] : null;
        if (on && I.ringAt && I.ring) boxes.push([I.ringAt.x - I.ring.R, I.ringAt.y - I.ring.R, I.ringAt.x + I.ring.R, I.ringAt.y + I.ring.R]);
        const nameAt = on ? [c[0], c[1] + px[1] * 23 / 48] : null;
        if (I.kind === "person") {
          const tall = Math.max(h, 1.2), pts = [0.15, 0.5, 0.85].map(k => new THREE.Vector3(0, tall * k, 0).applyMatrix4(I.root.matrixWorld));
          // Their card hangs from their feet, so it never covers them. A press on their name is theirs, as a tag's.
          out.push({ key: I.key, kind: "person", at, pts, live: () => I.at.clone(), name, boxes, nameAt,
                     label: `${I.card.title} · ${I.dim ? "room only" : "person"}`, card: I.card });
          continue;
        }
        out.push({ key: I.key, kind: I.kind === "beacon" ? "tag" : "scanner", at, name, boxes, nameAt,
                   label: I.kind === "beacon" ? `${I.card.title} · ${t("tag")}` : I.card.title, card: I.card });
      }
      // A group's chip and its words: a tap opens it round itself, or closes it (the flat maps' own).
      for (const C of chips.values()) {
        if (!C.round.sp.visible || !shown(C.host)) continue;
        C.host.root.updateMatrixWorld();
        const R = C.round.R, boxes = [[C.xy[0] - R, C.xy[1] - R, C.xy[0] + R, C.xy[1] + R]];
        if (C.label && C.labelAt) { const px = C.label.sp.userData.px(); boxes.push([C.labelAt[0] - px[0] / 2, C.labelAt[1] - px[1] * 23 / 48, C.labelAt[0] + px[0] / 2, C.labelAt[1] + px[1] * 23 / 48]); }
        out.push({ key: C.key, kind: "group", at: null, name: new THREE.Vector3(0, C.host.name.sp.position.y, 0).applyMatrix4(C.host.root.matrixWorld), boxes,
                   label: C.open ? t("Tap to put them back together")
                     : t("{n} too close to show apart: {names}. Tap to show each one, or zoom in.", { n: C.n, names: C.names.join(", ") }),
                   card: null, toggle: () => { if (C.toggle) C.toggle(C.key); } });
      }
      return out;
    },
    /** Where someone (or something) drawn is now: {x, y, z (world, y up,
     *  at their feet), floor (its id), elev (its floor's height), shown, walking}, or null. */
    whereOf(key){
      const I = items.get(key);
      return I && I.F ? { x: I.at.x, y: I.at.y, z: I.at.z, floor: I.F.fl.id, elev: I.F.fl.elev, shown: shown(I), walking: I.walking } : null;
    },
    /** The people and tags drawn and the room each is in now (the room
     *  their card says, "" for none): [{key, name, room}]. */
    rooms(){
      return [...items.values()].filter(I => I.F && (I.kind === "person" || I.kind === "beacon"))
        .map(I => ({ key: I.key, name: I.card ? I.card.title : I.key, room: I.room || "" }));
    },
    /** The people drawn, by name: [{key, name, floor, dim}]. */
    people(){
      return [...items.values()].filter(I => I.kind === "person" && I.F)
        .map(I => ({ key: I.key, name: I.card ? I.card.title : I.key, floor: I.F.fl.id, dim: !!I.dim }))
        .sort((a, b) => a.name.localeCompare(b.name) || a.key.localeCompare(b.key));
    },
    state(){
      const r = (v) => Math.round(v * 1000) / 1000;
      // A lifelike figure's walk as it stands now: how far each thigh is turned, and how high its hips are.
      const legs = (I) => { const J = I.body && I.body.g.userData && I.body.g.userData.parts && I.body.g.userData.parts.joints;
        return J ? { hips: J.legs.map(L => r(L.hip.rotation.x)), knees: J.legs.map(L => r(L.knee.rotation.x)), y: r(J.body.position.y) } : null; };
      // What stands on the floor under it: a tag's ring, a soft marker's disc (with a stem).
      const ring = (I) => I.halo || (I.body && I.body.g.userData.foot) || null;
      return [...items.values()].map(I => ({ key: I.key, kind: I.kind, legs: legs(I), floor: I.F ? I.F.fl.id : null, at: [r(I.at.x), r(I.at.y), r(I.at.z)],
        to: [r(I.to.x), r(I.to.y), r(I.to.z)], way: (I.way || []).map(p => [r(p.x), r(p.z)]), mode: I.mode, seat: I.seat ? I.seat.key : null, sitK: r(I.sitK || 0), idle: I.idle ? I.idle.kind : null,
        stillReads: I.stillReads || 0, noSeat: !!I.noSeat,
        yaw: r(I.yaw), walking: I.walking, walked: r(I.walked), marker: !!I.marker, plain: !!I.plain, shown: shown(I),
        name: I.name ? I.name.text : null, halo: I.halo ? r(I.halo.scale.x) : null, ground: ring(I) ? r(I.at.y + ring(I).position.y) : null,
        stem: I.stem ? I.stem.visible : null,
        // Where its name stands (the 3D placer's layoutNames): px from where it hangs, its line back, in a closed chip.
        nameAt: I.nameAt ? I.nameAt.map(v => Math.round(v * 10) / 10) : null, line: !!(I.line && I.line.visible), grouped: !!I.grouped,
        nameShown: !!(I.name && I.name.sp.visible),
        dim: !!I.dim, opacity: I.body ? Math.max(...(I.body.dimMats && I.body.dimMats.length ? I.body.dimMats.map(m => m.opacity) : [1])) : null,
        pinned: !!I.pinned, card: I.card ? { title: I.card.title, lines: I.card.lines.slice() } : null }));
    },
    /** The groups' chips drawn (names()): [{key, n, open, shown, words, members}]. */
    groups(){
      return [...chips.values()].map(C => ({ key: C.key, n: C.n, open: C.open, shown: C.round.sp.visible, words: C.label ? C.label.text : null, members: C.names.slice() }));
    },
    /** The trails drawn: [{owner, floor, shown, segments, alpha: [newest, oldest]}]. */
    trails(){
      return trailMeshes.map(m => {
        const a = m.geometry.attributes.color, al = [];
        for (let i = 0; i < a.count; i++) al.push(a.getW(i));
        return { owner: m.userData.owner, floor: m.userData.floor, shown: !!(m.parent && m.parent.visible), segments: a.count / 6,
                 colour: [a.getX(0), a.getY(0), a.getZ(0)].map(v => Math.round(v * 1000) / 1000),
                 alpha: [Math.max(...al), Math.min(...al)].map(v => Math.round(v * 1000) / 1000) };
      });
    },
    dispose(){
      dropTrails(); if (trailMat) trailMat.dispose(); trailMat = null;
      for (const k of [...items.keys()]) drop(k);
      for (const R of [markerRes, tagRes, blobRes]) if (R) for (const v of Object.values(R)) v.dispose();
      markerRes = null; tagRes = null; blobRes = null; since.clear();
    },
  };
}
