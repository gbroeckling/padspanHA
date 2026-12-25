// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// "No floor plan?" (owner, 2026-11-16): the ways to a plan for someone who has none, each with its steps, opened from
// Mapping → Upload. Every picture uploaded is still taken for a proper, to-scale plan; this is only for the person who
// says they have none. The kinds, in the order they are worth trying:
//   have    a drawing that already exists somewhere (the builder's, the listing's)
//   file    a plan another app already holds (plan_file_import.py: Easy Floorplan's card YAML, a DXF, Floorplanner's
//           FML), read on the server by the scan's own command into a plan drawn to scale, its rooms as outlines; or
//           Spatial Context's layout, where Home Assistant has that integration (#108): read here through its own
//           websocket commands, never written, and sent down the same command as a file (readSpatialContext)
//   scan    a room scan from an iPhone or iPad with LiDAR (Apple's RoomPlan: the .usdz most such apps share, its JSON,
//           or a DXF drawing of it, as OpenPlan3D exports), read on the server (padspan_ha/maps_scan_create) into a plan
//           drawn to scale, nothing to measure
//   vacuum  a robot vacuum's map (its own import, behind its setting)
//   sketch  the person's own drawing, photographed: uploaded as any picture, ticked "my own sketch" (not to scale: the
//           scale screen then takes a length each way, scale_nudge.js)
//   blank   nothing at all: a blank floor of the width and depth typed (padspan_ha/maps_blank_create), to scale
// `opts` of render: floors [[id, name]] and floorId() (the floor chosen on the upload card: the one a scan or a blank
// floor starts on; each asks for its own, so nothing here points at another part of the page), toBase64(file),
// onMade(map) (a scan or a blank floor was saved: go on to its rooms), onSketch() (tick "my own sketch" on the upload
// card), vacuumOn. The list opens straight under its own button, above the upload form the first and fourth ways use.
// Counted as words only (telemetry.ROUGH_PLAN_WORDS): opened, each kind opened, and what came of a scan or a blank floor.

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
// Its words in the panel's language (views/i18n.js; English is the key): the lists below are functions, read when drawn.
const { t, tn } = await import(`./i18n.js${V}`);
// The starter house's boxes still as made, and whether the house has rooms (setup_status.js: the one rule each).
const { starterBoxes, hasAnyRooms } = await import(`./setup_status.js${V}`);
// An outdoor "floor" (the fabric's __outside__, the registry's "outside", a garden): the panel's one rule, iso_lights.js.
const { isOutdoorFloorId } = await import(`./iso_lights.js${V}`);
// A Full Dataset ZIP (hundreds of MB of camera frames beside the scan): only its scan, read in the browser, is sent.
const SZ = await import(`./scan_zip.js${V}`).catch(() => null);

export const LINK = () => t("No floor plan? Ways to get one");
export const KINDS = Object.freeze(["have", "file", "scan", "vacuum", "sketch", "blank"]);
export const SCAN_MAX_BYTES = 2_800_000;      // the server's cap is on the base64 (ws_maps.SCAN_MAX_B64)
export const PICK_MAX = 6;                    // rooms one scan is said to cover at most (ws_maps.SCAN_PICK_MAX)
// The scanning app named in the steps (2026-12-18, the owner's first LiDAR scan: an iPhone 14 Pro, the spare bedroom):
// OpenPlan3D, a free open-source RoomPlan app. Its export has no USDZ; its CAD Drawing (DXF) reads to scale.
export const SCAN_APP_URL = "https://apps.apple.com/app/id6759076170";

const TITLES = () => ({
  have: [t("Look for a drawing you already have"), t("The quickest, and the most exact.")],
  file: [t("Import a plan from another app"), t("Easy Floorplan, a DXF drawing, Floorplanner or Spatial Context: drawn to scale, its rooms ready to link.")],
  // The scan gives the floor's walls, not its rooms (owner, 2026-11-16: in an open house a room is a matter of opinion).
  scan: [t("Scan the floor with an iPhone or iPad"), t("For a Pro model with LiDAR. Exact walls, and nothing to measure. You still say where each room is.")],
  vacuum: [t("Use your robovac's map"), t("If the robovac has already mapped the floor.")],
  sketch: [t("Draw it yourself and photograph it"), t("Rough is fine: rooms are told apart by calibration, not by the drawing.")],
  blank: [t("Start from a blank floor"), t("No picture at all: type the floor's size and draw the rooms on a grid.")],
});
const STEPS = () => ({
  have: [
    t("Places to look: the builder's or architect's drawings, the real-estate listing, the strata or council file, an insurance or appraisal report, the fire-escape plan on a wall."),
    t("A photo or a screenshot of it is enough. Hold the camera straight over the page so the drawing isn't slanted, and fill the frame with it."),
    t("Upload it with the form below. You'll set its scale from one length you know, then draw the rooms over it."),
  ],
  file: [
    t("Easy Floorplan (the Home Assistant card): edit the card, open its code editor, copy all of it into a text file and save it ending in .yaml."),
    t("A drawing from a CAD program: save or export the floor as DXF (as text, not binary; not DWG). Each closed polyline becomes a room's outline, named by the text inside it."),
    t("Floorplanner: export the project (Quick Export, where your project offers it) and pick the .fml file from the zip, or the zip itself."),
    t("Spatial Context (traced in Home Assistant): choose the floor and press Read it from Spatial Context. Its rooms, walls, doors and windows come across to scale; Spatial Context itself isn't changed."),
    t("Choose the floor it is and pick the file. Then choose each Home Assistant room and take its outline from the file: your rooms stay your Home Assistant areas."),
  ],
  scan: [
    t("You need an iPhone or iPad Pro with LiDAR (iPhone 12 Pro or newer Pro, iPad Pro 2020 or newer). Someone else's will do: they scan, and send you the file."),
    t("Install OpenPlan3D, a free room-scanning app (link below)."),
    t("In OpenPlan3D, press Start Scanning and walk slowly round the room, pointing the phone at every wall. Doors open, lights on."),
    t("On the finished scan, press the ↑ button (bottom right), then Export CAD Drawing (DXF), then Save to Files. Get the file onto this device."),
    t("Say which floor it is and pick the file, just below. PadSpan draws the plan from the scan's walls, to scale, with nothing to measure."),
  ],
  vacuum: [
    t("A robovac that Home Assistant can see (Valetudo, Dreame or Xiaomi) has a map of the floor it cleans."),
    t("Turn on Settings → Features → Robovac Import, then use Mapping → Layout → \"Import from a robovac\". It becomes a floor plan with its rooms."),
  ],
  sketch: [
    t("On plain paper, draw the outside walls of the floor first, as one shape. Then the walls between rooms, and a gap for each doorway."),
    t("Keep the proportions as true as you can, and write the length of one long wall running across and one running down. You'll type those two in."),
    t("Photograph it from straight above, the page filling the frame, in even light."),
    t("Press the button below: it ticks \"my own sketch\" on the upload form for you. PadSpan then takes a length each way, so each direction gets its own scale."),
  ],
  blank: [
    t("Pace or measure the floor's outside walls: its width and its depth. Rough numbers are fine; you can measure again later."),
    t("PadSpan makes an empty floor of that size with a line every metre. Draw each room on it by its corners, counting the lines."),
  ],
});

const tel = (ctx, w) => { if (ctx.state.dataMode === "live" && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("rough_plan:" + w); };
const st = (ctx) => ctx.state._roughPlan || (ctx.state._roughPlan = { open: false, kind: null, across: "", down: "", busy: false, msg: "", walk: null });
const redraw = (ctx) => ctx.actions.renderRooms();

// Counted once a page each (telemetry.ROUGH_PLAN_WALK): the button shown, a walk-through screen reached.
const _once = new Set();
const once = (ctx, w) => { if (!_once.has(w)) { _once.add(w); tel(ctx, w); } };
export function _resetCounts() { _once.clear(); }      // a test's new page
const REFUSED = { too_large: "size", unreadable: "unreadable", not_scan: "not_scan", empty: "empty", need_size: "no_unit", unknown_room: "room", several_rooms: "rooms",
  rooms_apart: "apart" };
// The scan's room refused (not drawn on the floor; a scan of several rooms, which goes into none; rooms picked together
// that don't touch): said as it is, with no "check the file" after it.
const ROOM_REFUSED = new Set(["unknown_room", "several_rooms", "rooms_apart"]);
const wallsBand = (n) => (n <= 4 ? "1_4" : n <= 12 ? "5_12" : n <= 30 ? "13_30" : "gt30");
const onPhone = () => typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;
// Rooms on a scanned plan (owner, 2026-11-16: a drawn room is the person's decision and comes first; the scan's own
// outline is an option beside it). A corner clicked close to a scanned wall end lands on it, and a scanned room's
// outline can be taken whole for the room chosen. Both read the plan's own `scan.rooms` (fractions of the picture).
export const SNAP_FRAC = 0.02;    // how close, as a share of the picture's width, a click must be to a scanned corner
const scanRooms = (map) => (map && map.kind === "scan" && map.scan && Array.isArray(map.scan.rooms) ? map.scan.rooms : []).filter(r => Array.isArray(r.points) && r.points.length >= 3);
export const hasScanRooms = (map) => scanRooms(map).length > 0;
/** The scanned wall end nearest [x, y] (fractions) within SNAP_FRAC, or null. (`scan.corners`, the walls' own ends;
 *  a scan from before they were kept: its outlines' corners.) */
export function scanCorner(map, x, y) {
  const ar = map && map.image && map.image.width > 0 && map.image.height > 0 ? map.image.height / map.image.width : 1;
  let best = null, bd = SNAP_FRAC;
  const ends = hasScanRooms(map) && Array.isArray(map.scan.corners) && map.scan.corners.length ? map.scan.corners : scanRooms(map).flatMap(r => r.points);
  for (const p of ends) {
    const d = Math.hypot(p[0] - x, (p[1] - y) * ar);
    if (d < bd) { bd = d; best = [p[0], p[1]]; }
  }
  return best;
}
/** The outline of the scanned room [x, y] is inside (the smallest, where they overlap), or null. */
export function scanRoomAt(map, x, y) {
  const inside = (pts) => { let c = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const a = pts[i], b = pts[j]; if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c; } return c; };
  const area = (pts) => Math.abs(pts.reduce((s, p, i) => { const q = pts[(i + 1) % pts.length]; return s + p[0] * q[1] - q[0] * p[1]; }, 0));
  const hit = scanRooms(map).filter(r => inside(r.points)).sort((a, b) => area(a.points) - area(b.points))[0];
  return hit ? hit.points.map(p => [p[0], p[1]]) : null;
}
/** The outline a plan file names after `room` (an Easy Floorplan room linked to that area, or named as it), or null. */
export function scanRoomNamed(map, room) {
  const want = String(room || "").trim().toLowerCase();
  const hit = want ? scanRooms(map).find(r => String(r.name || "").trim().toLowerCase() === want) : null;
  return hit ? hit.points.map(p => [p[0], p[1]]) : null;
}
/** The scanned outline whose own label (a RoomPlan section: "Kitchen", "Bedroom") names `room` first among the floor's
 *  rooms (the server's `suggest`, roomplan_import.suggest_rooms, 2026-12-21), when no outline is named after it:
 *  {points, label} or null. A label naming the room only after another room is no suggestion for it. */
// RoomPlan's own room labels (roomplan_import._label_words), in the panel's language.
const SCAN_LABELS = () => ({ "Living room": t("Living room"), "Kitchen": t("Kitchen"), "Bedroom": t("Bedroom"), "Bathroom": t("Bathroom"),
  "Dining room": t("Dining room") });
export function scanRoomLabelled(map, room) {
  if (!room || scanRoomNamed(map, room)) return null;
  const hit = scanRooms(map).find(r => Array.isArray(r.suggest) && r.suggest[0] === room);
  const label = hit ? String(hit.name || "") : "";
  return hit ? { points: hit.points.map(p => [p[0], p[1]]), label: SCAN_LABELS()[label] || label } : null;
}
/** Counted: a scanned outline taken by its label. */
export const labelUsed = (ctx) => { if (ctx.state.dataMode === "live" && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("scan_storey:label_used"); };
/** Counted: a room given the outline its plan file names after it. */
export const fileRoomNamed = (ctx) => tel(ctx, "file_room_named");
// What a plan file had that PadSpan left out, by kind (plan_file_import.SKIP_KINDS), in the panel's language.
export const FILE_SKIP_WORDS = () => ({
  devices: (n) => tn(n, "1 device with its entity (PadSpan places its own receivers)", "{n} devices with their entities (PadSpan places its own receivers)"),
  furniture: (n) => tn(n, "1 piece of furniture", "{n} pieces of furniture"),
  annotations: (n) => tn(n, "1 text, label or dimension", "{n} texts, labels and dimensions"),
  small_shapes: (n) => tn(n, "1 closed shape too small to be a room", "{n} closed shapes too small to be rooms"),
  thin_shapes: (n) => tn(n, "1 long thin shape, drawn as a wall instead of a room", "{n} long thin shapes, drawn as walls instead of rooms"),
  curves: (n) => tn(n, "1 curved line, drawn straight", "{n} curved lines, drawn straight"),
  other_designs: (n) => tn(n, "1 other design of this floor", "{n} other designs of this floor"),
  rooms_over: (n) => tn(n, "1 room past the 60 a plan keeps", "{n} rooms past the 60 a plan keeps"),
  bad: (n) => tn(n, "1 item that couldn't be read", "{n} items that couldn't be read"),
  other: (n) => tn(n, "1 other item PadSpan doesn't use", "{n} other items PadSpan doesn't use"),
});
/** The line saying what a plan file had that was left out ([{what, n}], the server's `skipped`), or "". */
export function skippedText(list) {
  const words = FILE_SKIP_WORDS();
  const parts = (Array.isArray(list) ? list : []).filter(s => s && words[s.what] && Number(s.n) > 0).map(s => words[s.what](Number(s.n)));
  return parts.length ? t("Left out of the file: {list}.", { list: parts.join("; ") }) : "";
}
/** The same line for a plan drawn from a file, from what its record keeps (`scan.skipped`). */
export const skippedLine = (map) => (map && map.kind === "scan" && map.scan ? skippedText(map.scan.skipped) : "");

/** Counted: a corner landed on a scanned wall end (once a page), a scanned outline taken for a room. */
export const scanCounted = (ctx, w) => (w === "scan_snap" ? once(ctx, w) : tel(ctx, w));
export const SIZE_OFF = 0.1;      // a drawn room this far from the scan's measured size (either way) is said to be off
/** How far a drawn room's size is from the scan's, as a share (the two compared long side to long side). */
const sizeOff = (p) => { const a = [...(p.size_scan_m || [])].sort((x, y) => x - y), b = [...(p.size_room_m || [])].sort((x, y) => x - y);
  return a.length === 2 && b.length === 2 && b[0] > 0 && b[1] > 0 ? Math.max(Math.abs(a[0] - b[0]) / b[0], Math.abs(a[1] - b[1]) / b[1]) : 0; };
/** What came of placing the scan among the floor's rooms (the server's `placed`), in words; "" where the floor has none. */
export function placedWords(ctx, p) {
  if (!p) return "";
  if (!p.fit) return " " + t("It couldn't be matched to this floor's rooms, so it starts where every new plan does: line it up in Mapping → Line up floors.");
  // Over several rooms together (picked so, or found: an open-plan living room and kitchen), named together.
  const named = p.room || (Array.isArray(p.rooms) && p.rooms.length ? p.rooms.join(" + ") : "");
  const L = (m) => PM.lengthText(m, PM.feetOn(ctx)), where = named || t("this floor's rooms");
  let say;
  if (named && p.size_scan_m && p.size_room_m) {
    const [a, b] = [...p.size_scan_m].sort((x, y) => y - x), [c, d] = [...p.size_room_m].sort((x, y) => y - x);
    say = " " + (sizeOff(p) > SIZE_OFF
      ? t("It was placed over {room}: the scan measures {a} by {b}, and {room} is drawn {c} by {d}. The scan is the measured one, so the drawn room is off.", { room: named, a: L(a), b: L(b), c: L(c), d: L(d) })
      : t("It was placed over {room}: the scan measures {a} by {b}, and {room} is drawn {c} by {d}.", { room: named, a: L(a), b: L(b), c: L(c), d: L(d) }));
  } else {
    say = " " + t("It was placed over {where}.", { where });
  }
  if (p.fits_both_ways) say += " " + t("Its outline fits both ways round: check its doors are on the right walls, and turn it in Mapping → Line up floors if not.");
  return say;
}

/** The quiet line on the upload card. */
export function link(ctx) {
  const { el } = ctx.helpers, s = st(ctx);
  once(ctx, "seen");
  const a = el("button", { class: "btn inline", "data-rough": "link", style: "font-size:12px" }, s.open ? t("Hide the ways to get a floor plan") : LINK());
  a.addEventListener("click", () => { s.open = !s.open; if (s.open) tel(ctx, "opened"); else dropAsked(s); redraw(ctx); });
  return el("div", { style: "margin:8px 0" }, [a]);
}
export const isOpen = (ctx) => st(ctx).open;
/** A file's questions left standing ("Which room is this?", a unit slip) dropped: the step or the guide closed. */
const dropAsked = (s) => Object.assign(s, { ask: null, unit: null, how: {}, fileUnit: null, storeys: null });

async function makeBlank(ctx, opts) {
  const s = st(ctx);
  s.busy = true; s.msg = ""; redraw(ctx);
  let r;
  try { r = await ctx.actions.callWS({ type: "padspan_ha/maps_blank_create", floor_id: s.floor, across: String(s.across).trim(), down: String(s.down).trim() }); }
  catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  s.busy = false;
  if (!r || r.ok === false) { tel(ctx, "blank_refused"); s.msg = (r && r.message) || t("The blank floor couldn't be made."); redraw(ctx); return; }
  tel(ctx, "blank_made");
  Object.assign(s, { open: false, kind: null, across: "", down: "" });
  await opts.onMade(r.map);
}

/** A scan file sent to be drawn. `how`: what the person has answered for this file, kept with it (s.how) until another
 *  file is picked: room, "Which room is this?" (asked by the server when the scan's own label points to rooms of the
 *  floor, or two rooms fit about as well: code which_room); unit, and fix, the unit it is read in (asked when it looks
 *  drawn in feet or inches: code unit_slip). Nothing is written while a question stands. */
async function readScan(ctx, opts, file, how = null) {
  const s = st(ctx);
  if (!file) return;
  const z = SZ && await SZ.scanOf(file);           // a Full Dataset ZIP: its scan, or why it can't be read
  if (z && z.refused) { tel(ctx, "scan_refused"); s.msg = z.refused; redraw(ctx); return; }
  file = z || file;
  s.refused = "";
  s.how = how ? { ...(s.how || {}), ...how } : {};
  s.ask = how ? s.ask : null;
  s.unit = null;
  if (file.size > SCAN_MAX_BYTES) { tel(ctx, "scan_refused"); tel(ctx, "scan_refused_size"); s.msg = t("This file is too large to be a room scan (2.8 MB at most). A scan of a whole floor is usually under 2 MB: in the scanning app, export the room scan itself (DXF or USDZ), not a 3D photo model of it."); redraw(ctx); return; }
  s.busy = true; s.msg = ""; redraw(ctx);
  let r;
  const keys = floorRoomKeys(opts, s.floor), room = s.room && keys.includes(s.room) ? s.room : "";
  const also = room ? (s.also || []).filter(n => n !== room && keys.includes(n)).slice(0, PICK_MAX - 1) : [];    // "It also covers:" ticked
  try { r = await ctx.actions.callWS({ type: "padspan_ha/maps_scan_create", floor_id: s.floor, file_base64: await opts.toBase64(file),
    name: String(file.name || "").replace(/\.[^.]+$/, "").slice(0, 120), ...(room ? (also.length ? { rooms: [room, ...also] } : { room }) : {}), ...(s.how.room ? {} : { ask_room: true }),
    ...(s.how.unit ? {} : { ask_unit: true }), ...(s.how.fix ? { unit_fix: s.how.fix } : {}), ...(s.how.level ? { level: s.how.level } : {}) }); }
  catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  s.busy = false;
  s.storeys = null;
  // A scan of several storeys (roomplan_import._storeys): which one is the floor chosen above? Asked, the file kept.
  if (r && r.ok === false && r.code === "pick_level" && Array.isArray(r.levels) && r.levels.length) {
    s.storeys = { file, levels: r.levels };
    redraw(ctx); return;
  }
  if (r && r.ok === false && UNIT_WORDS()[r.unit_slip]) {  // drawn in feet or inches? Said, and read so only on a press
    s.unit = { file, key: r.unit_slip, only: r.code !== "unit_slip" };
    tel(ctx, "scan_unit_slip");
    if (r.code === "unit_slip") { redraw(ctx); return; }
  }
  if (r && r.ok === false && r.code === "which_room") {     // asked, never guessed: the room field raised, the file kept
    s.ask = { file, suggest: Array.isArray(r.suggest) ? r.suggest : [], suggested: r.suggested || "", tie: Array.isArray(r.near_tie) && r.near_tie.length ? r.near_tie : null };
    tel(ctx, "scan_room_asked");
    if (s.ask.tie) tel(ctx, "scan_room_tie");
    redraw(ctx); return;
  }
  s.ask = null;
  if (!r || r.ok === false) {
    tel(ctx, "scan_refused");
    tel(ctx, "scan_refused_" + (REFUSED[r && r.code] || "unreadable"));
    // A plan file with no unit: the scan's step has no width to type, so it says what to do instead (plan_file_import
    // need_size; a DXF's, `why` dxf_no_unit, can also be exported again with one: an Easy Floorplan card can't).
    s.refused = (r && r.code) || "";
    if (s.refused === "several_rooms") { s.room = ""; s.also = []; _notePicks(s); }   // back to "Let PadSpan work it out", for the file
                                                          // picked again, the way-back note too (review 2026-12-20)
    s.msg = s.refused === "unknown_room" ? t("That room isn't drawn on this floor. Pick another, or let PadSpan work it out.")
      : s.refused === "several_rooms" ? t("This scan has several rooms, so it can't go into one. Pick the file again and PadSpan works out where it goes.")
      : s.refused === "rooms_apart" ? t("Those rooms don't touch, so one scan can't cover them all. Pick rooms side by side, or let PadSpan work it out.")
      : s.refused === "need_size" ? (r.why === "dxf_no_unit" ? t("This drawing has no unit, so its size can't be known. Export it again with a unit (metres or millimetres), or give it in Mapping → Upload under \"Import a plan from another app\", where you can type its width.") : t("This plan file has no unit, so its size can't be known here. Give it in Mapping → Upload under \"Import a plan from another app\", where you can type its width."))
      : (r && r.message) || t("The scan couldn't be read."); redraw(ctx); return;
  }
  tel(ctx, "scan_made");
  if (room) tel(ctx, "scan_room_picked");                   // once a scan: counted when it is made, not each time it is sent
  if (s.how.fix) tel(ctx, "scan_unit_fixed");
  tel(ctx, r.file === "json" ? "scan_json" : r.file === "dxf" ? "scan_dxf" : "scan_usdz");
  tel(ctx, "scan_walls_" + wallsBand(Number(r.walls) || 0));
  if (r.named) tel(ctx, "scan_named");
  if (onPhone()) tel(ctx, "scan_phone");
  if (r.placed) {
    // A scan put into the room picked for it is counted apart (scan_placed_picked): autoplace's own counts stay its own.
    tel(ctx, r.placed.fit ? (r.placed.picked ? "scan_placed_picked" : r.placed.fits_both_ways ? "scan_placed_both" : "scan_placed") : "scan_unplaced");
    if (r.placed.fit && sizeOff(r.placed) > SIZE_OFF) tel(ctx, "scan_size_differs");
  }
  // A passage its outline was closed across (no wall, no door there): an open doorway, or glass the phone saw through.
  // A pocket's mouth (`pocket`): the outline went round the space behind it, kept in the room, which is the room's only
  // if the owner says so (plan_file_import's warning; review 2026-12-21 B2).
  const said = ((r.map && r.map.scan && r.map.scan.passages) || []).filter(q => q && q.confirm);
  const passages = said.filter(q => !q.pocket), pockets = said.filter(q => q.pocket);
  const widest = (qs) => PM.lengthText(Math.max(...qs.map(q => Number(q.width_m) || 0)), PM.feetOn(ctx));
  const where = placedWords(ctx, r.placed) + (passages.length ? " " + tn(passages.length,
    "Its outline was closed across an opening with no door ({w} wide): check it is an open passage, not glass.",
    "Its outline was closed across {n} openings with no door (up to {w} wide): check each is an open passage, not glass.",
    { w: widest(passages) }) : "") + (pockets.length ? " " + tn(pockets.length,
    "A space behind an opening ({w} wide), closed only by walls the scan missed, was kept in the room: an alcove, a bay, or a hall seen through a doorway. Check it is part of the room.",
    "{n} spaces behind openings (up to {w} wide), closed only by walls the scan missed, were kept in the room: an alcove, a bay, or a hall seen through a doorway. Check each is part of the room.",
    { w: widest(pockets) }) : "") + storeyWords(ctx, r) + rescanWords(r);
  s.room = ""; s.also = [];                    // the next scan of this floor is of another room: asked afresh
  if (walking(ctx)) {                          // the walk-through says so itself, on its last screen
    _forget();
    Object.assign(s, { walk: walkSteps().length, made: { id: r.map.id, walls: r.walls, where } });
    if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
    redraw(ctx);
    return;
  }
  Object.assign(s, { open: false, kind: null });
  if (ctx.toast) ctx.toast(tn(r.walls, "Scan read: 1 wall, drawn to scale. Its scale is set.", "Scan read: {n} walls, drawn to scale. Its scale is set.") + where);
  await opts.onMade(r.map);
}

// A plan file refused, in the panel's language: by what the server says more of (`why`), else by its code.
const FILE_WHY = () => ({
  binary_dxf: t("This is a binary DXF. Save it again as an ASCII (text) DXF and pick that."),
  dwg: t("This is a DWG drawing. Save or export it as DXF and pick that."),
  fml_xml: t("This is Floorplanner's older XML form of FML, which PadSpan doesn't read. Export the project again for the newer JSON form."),
  sh3d: t("This is a Sweet Home 3D file. Import it in Mapping → Layout with 📐 Import floorplan."),
  sc_no_scale: t("This floor has no scale in Spatial Context, and no doors to judge one by. Set scale on it in Spatial Context, or type the drawing's width above and read it again."),
  // Too many walls or wall points, counted: not its size, so its Set scale isn't what to check (SC_CODE.too_big).
  sc_too_many: t("This floor in Spatial Context has more walls than a floor of a house (3,000 at most), or its doors and windows sit on walls traced with too many points, so it wasn't drawn. Trace its walls there with fewer points."),
  no_card: t("No Easy Floorplan card was found in this file. In the dashboard, edit the card, open its code editor and copy all of it into the file."),
});
const FILE_CODE = () => ({
  need_size: t("This file has no unit. Type the drawing's width above (outside wall to outside wall) and pick the file again."),
  too_large: t("This file is too large (2.8 MB at most). Save only the floor plan, without other drawings or pictures, and try again."),
  too_big: t("This drawing is larger than a floor of a house (200 m at most), so it wasn't drawn. Check its unit, or type its width above."),
  empty: t("Nothing to draw: no walls or rooms were found in this file."),
  unreadable: t("This file couldn't be read as a plan. PadSpan reads Easy Floorplan YAML, DXF saved as text, and Floorplanner FML."),
});
// The same refusals for a floor read from Spatial Context (readSpatialContext): no file was picked, and it has a scale
// of its own (Set scale) rather than a unit, so FILE_CODE's words about a file don't fit.
const SC_CODE = () => ({
  too_large: t("Spatial Context's layouts are too large to read here (2.8 MB at most), so nothing was drawn."),
  too_big: t("This floor is larger than a floor of a house (200 m at most) at its scale in Spatial Context, so it wasn't drawn. Check Set scale on it there."),
  empty: t("Spatial Context has no floor traced yet. Trace one there first."),
  unreadable: t("Spatial Context couldn't be read. Check it is set up in Home Assistant, and try again."),
});

/** A plan file from another app, down the scan's own command (padspan_ha/maps_scan_create): `level`, which of the
 *  file's floors, once it has said it has several (the file is kept until then, so it isn't picked twice). */
async function readFile(ctx, opts, level, how = null) {
  const s = st(ctx), f = s.file;
  if (!f) return;
  s.fileHow = { ...(s.fileHow || {}), ...(how || {}) };     // a unit answered for this file (planFile clears it)
  s.fileUnit = null;
  s.busy = true; s.msg = ""; redraw(ctx);
  let r;
  try { r = await ctx.actions.callWS({ type: "padspan_ha/maps_scan_create", floor_id: s.floor, file_base64: f.b64, name: f.name,
    across: String(s.fileAcross || "").trim(), ...(level ? { level } : {}), ...(s.fileHow.unit ? {} : { ask_unit: true }),
    ...(s.fileHow.fix ? { unit_fix: s.fileHow.fix } : {}) }); }
  catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  s.busy = false;
  if (r && r.ok === false && UNIT_WORDS()[r.unit_slip]) {   // drawn in feet or inches? Said, and read so only on a press
    s.fileUnit = { key: r.unit_slip, level, only: r.code !== "unit_slip" };
    tel(ctx, "file_unit_slip");
    if (r.code === "unit_slip") { redraw(ctx); return; }
  }
  if (r && r.ok === false && r.code === "pick_level" && Array.isArray(r.levels) && r.levels.length) {
    tel(ctx, "file_levels");
    s.levels = r.levels; s.levelsWhy = r.why || ""; redraw(ctx); return;
  }
  if (!r || r.ok === false) {
    const code = r && r.code;
    tel(ctx, "file_refused");
    if (code === "too_large") tel(ctx, "file_refused_size");
    else if (code === "need_size") tel(ctx, "file_refused_need_size");
    else if (code === "empty") tel(ctx, "file_refused_empty");
    else tel(ctx, "file_refused_unreadable");
    // The server's "too large" is either the file's size or a drawing larger than a house (its words say which).
    const said = code === "too_large" && /larger than a floor/.test((r && r.message) || "") ? "too_big" : code;
    const words = f.sc ? SC_CODE() : FILE_CODE();
    s.msg = FILE_WHY()[r && r.why] || words[said] || (r && r.message) || words.unreadable;
    s.levels = null; redraw(ctx); return;
  }
  tel(ctx, "file_made");
  if (s.fileHow.fix) tel(ctx, "file_unit_fixed");          // once a file: counted when it is drawn
  if (r.file === "easy_floorplan") tel(ctx, "file_easy_floorplan");
  else if (r.file === "dxf") tel(ctx, "file_dxf");
  else if (r.file === "floorplanner") tel(ctx, "file_floorplanner");
  else if (r.file === "spatial_context") tel(ctx, "file_spatial_context");
  if (r.scale === "doors") tel(ctx, "file_doors_scale");
  if (Array.isArray(r.skipped) && r.skipped.length) tel(ctx, "file_skipped");
  Object.assign(s, { open: false, kind: null, file: null, levels: null, fileAcross: "" });
  const left = skippedText(r.skipped);
  if (ctx.toast) ctx.toast(tn(r.rooms, "Plan read: 1 room outline, drawn to scale.", "Plan read: {n} room outlines, drawn to scale.")
    + (r.scale === "doors" ? " " + (f.sc ? t("This floor has no scale in Spatial Context, so its scale was taken from its doors: set scale on it there, or measure one length, to make it exact.")
      : t("The file has no unit, so its scale was taken from its doors: measure one length to make it exact.")) : "")
    + (left ? " " + left : "") + placedWords(ctx, r.placed));
  await opts.onMade(r.map);
}

// Spatial Context's layouts as the server reads them (plan_file_import.SC_FORMAT): each floor it has a layout for, with
// only what a plan is drawn from.
export const SC_FORMAT = "spatial_context.layouts";
const SC_KEYS = ["rooms", "walls", "openings", "pins", "scale"];
/** Whether this Home Assistant has Spatial Context (its integration loaded). */
export const hasSpatialContext = (ctx) => !!(ctx && ctx.hass && ctx.hass.config && Array.isArray(ctx.hass.config.components)
  && ctx.hass.config.components.includes("spatial_context"));

/** Spatial Context's floor layouts, read through its own websocket commands (spatial_context/list_floors and
 *  spatial_context/get_layout, an administrator's there as this import is here; read, never written), sent down the
 *  plan file's own path as one file: the floor chosen above is drawn from its layout there. A floor is asked for unless
 *  Spatial Context says it has no layout (has_layout false; an older Spatial Context doesn't say, and get_layout answers
 *  an empty floor for one never traced), and sent only with rooms or walls traced on it. */
async function readSpatialContext(ctx, opts) {
  const s = st(ctx);
  tel(ctx, "file_sc");
  s.busy = true; s.msg = ""; s.levels = null; s.file = null; redraw(ctx);     // a file picked before is read no more
  let floors = null;
  try {
    const list = await ctx.actions.callWS({ type: "spatial_context/list_floors" });
    floors = [];
    for (const f of (list && Array.isArray(list.floors) ? list.floors : []).filter(f => f && f.floor_id && f.has_layout !== false).slice(0, 40)) {
      const lay = await ctx.actions.callWS({ type: "spatial_context/get_layout", floor_id: f.floor_id });
      const traced = lay && ((Array.isArray(lay.rooms) && lay.rooms.length) || (Array.isArray(lay.walls) && lay.walls.length));
      if (traced) floors.push({ floor_id: f.floor_id, name: f.name || f.floor_id,
        layout: Object.fromEntries(SC_KEYS.filter(k => lay[k] !== undefined).map(k => [k, lay[k]])) });
    }
  } catch (_e) { floors = null; }
  s.busy = false;
  if (!floors || !floors.length) {
    tel(ctx, "file_sc_failed");
    s.msg = floors ? SC_CODE().empty : SC_CODE().unreadable;
    redraw(ctx); return;
  }
  const blob = new Blob([JSON.stringify({ format: SC_FORMAT, version: 1, floors })], { type: "application/json" });
  if (blob.size > SCAN_MAX_BYTES) { tel(ctx, "file_sc_failed"); s.msg = SC_CODE().too_large; redraw(ctx); return; }
  s.file = { b64: await opts.toBase64(blob), name: "", sc: true };
  s.fileHow = {}; s.fileUnit = null;
  await readFile(ctx, opts, null);
}

/** The plan file's picker: read once, then sent (again with a floor of the file, if it has several). */
function planFile(ctx, opts) {
  const { el } = ctx.helpers, s = st(ctx);
  const file = el("input", { type: "file", accept: ".yaml,.yml,.json,.dxf,.fml,.zip", "data-rough": "plan-file", style: "font-size:14px;max-width:100%" });
  if (s.busy) file.disabled = true;
  file.addEventListener("change", async () => {
    const picked = file.files && file.files[0];
    if (!picked) return;
    const z = SZ && await SZ.scanOf(picked);
    if (z && z.refused) { tel(ctx, "file_refused"); s.msg = z.refused; redraw(ctx); return; }
    const f = z || picked;
    if (f.size > SCAN_MAX_BYTES) { tel(ctx, "file_refused"); tel(ctx, "file_refused_size"); s.msg = FILE_CODE().too_large; redraw(ctx); return; }
    s.file = { b64: await opts.toBase64(f), name: String(f.name || "").replace(/\.[^.]+$/, "").slice(0, 120) };
    s.levels = null; s.fileHow = {}; s.fileUnit = null;
    await readFile(ctx, opts, null);
  });
  return file;
}

/** "Which floor is it?": the floors of the house, starting on the one the upload form has chosen. A room scan's
 *  (`scan`) starts on an indoor floor (2026-12-18): an outdoor one only when the person picks it. */
function floorPick(ctx, opts, big = false, scan = false, onFloor = null) {
  const { el } = ctx.helpers, s = st(ctx), floors = opts.floors || [];
  if (scan && !s.floorPicked && isOutdoorFloorId(s.floor)) s.floor = "";
  const usable = (id) => floors.some(([f]) => f === id) && !(scan && isOutdoorFloorId(id));
  const indoor = (scan && floors.find(([id]) => !isOutdoorFloorId(id))) || floors[0] || [];
  if (!floors.some(([id]) => id === s.floor)) s.floor = usable(opts.floorId && opts.floorId()) ? opts.floorId() : (indoor[0] || "");
  const sel = el("select", { class: "select", "data-rough": "floor", style: big ? "font-size:16px;min-height:44px;max-width:100%" : "max-width:100%" });
  for (const [id, name] of floors) { const o = el("option", { value: id }, name); if (id === s.floor) o.selected = true; sel.appendChild(o); }
  sel.addEventListener("change", () => { s.floor = sel.value; s.floorPicked = true; if (onFloor) onFloor(); if (walking(ctx)) _notePicks(s); });
  return sel;
}

// A unit slip (plan_file_import.unit_slip): what is said, and the press that reads the file so.
const UNIT_WORDS = () => ({
  ft: [t("This file looks like it is in feet, not metres."), t("Read it in feet")],
  in: [t("This file looks like it is in inches, not metres."), t("Read it in inches")],
  m_ft: [t("This file looks like it is in metres, not feet."), t("Read it in metres")],
  m_in: [t("This file looks like it is in metres, not inches."), t("Read it in metres")],
});
/** The note and its press: `onFix` reads it in that unit, `onKeep` (none where it can't be drawn as it is) as it is. */
function unitBox(ctx, key, onFix, onKeep, big = false) {
  const { el } = ctx.helpers, [said, read] = UNIT_WORDS()[key] || [];
  if (!said) return null;
  const box = el("div", { "data-rough": "unit-slip", style: "margin:6px 0;padding:8px 10px;border:1px solid #f59e0b;border-radius:8px;background:#1f1a0a" });
  box.appendChild(P(ctx, said, big ? "font-size:16px;margin:0 0 6px" : "font-size:13px;margin:0 0 6px"));
  box.appendChild(row(ctx, [btn(ctx, read, onFix, { primary: true, attrs: { "data-rough": "unit-fix", ...(big ? { style: BIG } : {}) } }),
    ...(onKeep ? [btn(ctx, t("Keep it as it is"), onKeep, { attrs: { "data-rough": "unit-keep", ...(big ? { style: BIG } : {}) } })] : [])]));
  return box;
}
/** The scan step's unit note (readScan's s.unit). */
function scanUnit(ctx, opts, big = false) {
  const s = st(ctx), u = s.unit;
  return u ? unitBox(ctx, u.key, () => readScan(ctx, opts, u.file, { unit: true, fix: u.key }),
    u.only ? null : () => readScan(ctx, opts, u.file, { unit: true }), big) : null;
}

/** A storey of a scan of several (roomplan_import._storeys: {id, name, n, named, elevation_m}) as the person reads it:
 *  the scanning app's own name, else "Storey 2"; its height over the lowest where the file says. Any other file's floor
 *  (a DXF's, an Easy Floorplan's) by its own name. */
export function storeyName(ctx, lv) {
  if (!lv) return "";
  const name = lv.named || !lv.n ? String(lv.name || lv.id) : t("Storey {n}", { n: lv.n });
  return typeof lv.elevation_m === "number" && lv.elevation_m > 0 ? t("{name} ({h} up)", { name, h: PM.lengthText(lv.elevation_m, PM.feetOn(ctx)) }) : name;
}

/** "This scan has several storeys": which one is the floor chosen above (readScan's pick_level), each a press that
 *  draws that storey. */
function storeyAsked(ctx, opts, big = false) {
  const { el } = ctx.helpers, s = st(ctx), q = s.storeys;
  if (!q) return null;
  const box = el("div", { "data-rough": "storey-asked", style: "margin:6px 0;padding:8px 10px;border:1px solid #f59e0b;border-radius:8px;background:#1f1a0a" });
  box.appendChild(P(ctx, t("This scan has several storeys. Which one is the floor chosen above?"), big ? "font-size:16px;margin:0 0 6px" : "font-size:13px;margin:0 0 6px"));
  box.appendChild(row(ctx, q.levels.map(lv => btn(ctx, storeyName(ctx, lv), () => { if (!s.busy) readScan(ctx, opts, q.file, { level: lv.id }); },
    { disabled: s.busy, attrs: { "data-rough": "storey", ...(big ? { style: BIG } : {}) } }))));
  return box;
}

/** What came of a scan of several storeys: its other storeys and the floors they go on (the server's `storeys`). */
export function storeyWords(ctx, r) {
  const others = (r && r.storeys && Array.isArray(r.storeys.others) ? r.storeys.others : []);
  if (!others.length) return "";
  // clash: two of its storeys landed on one floor (scan_history.storey_floors): the nearer kept it, this one is asked.
  const go = others.filter(o => o.floor_id), clash = others.filter(o => !o.floor_id && o.clash), none = others.filter(o => !o.floor_id && !o.clash);
  let out = go.length ? " " + t("The scan also holds {storeys}: choose {floors} and pick the same file again to draw them there.",
    { storeys: go.map(o => storeyName(ctx, o)).join(", "), floors: [...new Set(go.map(o => o.floor))].join(", ") }) : "";
  if (go.some(o => o.height_differs)) out += " " + t("Its storeys' heights don't match the floors' heights here: check Floor Heights in Mapping → Line up floors.");
  if (none.length) out += " " + t("It also holds {storeys}, with no floor of the house to go on.", { storeys: none.map(o => storeyName(ctx, o)).join(", ") });
  if (clash.length) out += " " + t("It also holds {storeys}, at the height of {floors} like another of its storeys: choose the floor it belongs on and pick the same file again to draw it there.",
    { storeys: clash.map(o => storeyName(ctx, o)).join(", "), floors: [...new Set(clash.map(o => o.clash))].join(", ") });
  return out;
}

/** A new scan of a room or floor scanned before (scan_history.py): said, and where to see what changed. */
export function rescanWords(r) {
  const o = r && r.rescan_of;
  return o ? " " + t("It is a new scan of {name}: its row in the Library shows what changed, and nothing moves until you say.", { name: o.name || t("an earlier scan") }) : "";
}

/** The question raised after a scan's file was picked (readScan's which_room): why it is asked, and the press that
 *  draws the plan with the room chosen above, or none. A tie names the rooms of its two places (roomplan_import's
 *  near_tie): two names, two rooms; more, one place or both is rooms taken together, said so (review 2026-12-21 C6). */
function roomAsked(ctx, opts, big = false) {
  const { el } = ctx.helpers, s = st(ctx), ask = s.ask;
  if (!ask) return null;
  const box = el("div", { "data-rough": "room-asked", style: "margin:6px 0;padding:8px 10px;border:1px solid #f59e0b;border-radius:8px;background:#1f1a0a" });
  box.appendChild(P(ctx, ask.tie ? (ask.tie.length > 2 ? t("Two places fit about as well, one or both of them several rooms together: which rooms does the scan cover? Pick one, and tick the others it covers.")
    : t("Two rooms fit about as well: which room is this?"))
    : t("The scan names this kind of room, so the rooms that match are listed first: which room is this?"), big ? "font-size:16px;margin:0 0 6px" : "font-size:13px;margin:0 0 6px"));
  box.appendChild(row(ctx, [btn(ctx, t("Draw the plan"), () => readScan(ctx, opts, ask.file, { room: true }),
    { primary: true, disabled: s.busy, attrs: { "data-rough": "room-go", ...(big ? { style: BIG } : {}) } })]));
  return box;
}

/** "Which room is it?" (2026-12-20, the owner's pick: optional): the rooms drawn on the scan's floor (`opts.rooms(floor)`:
 *  their keys in the model's room_geometry_m, which the server places it by), first "Let PadSpan work it out" (s.room
 *  ""). Follows the floor picker: `refill()` after a floor change, the pick kept only if that floor has it too.
 *  "It also covers:" (2026-12-21, an open-plan living room and kitchen in one scan): with a room picked, the floor's
 *  other rooms to tick (s.also), sent together as the rooms the scan covers (`also`, shown only with a room picked). */
const floorRoomKeys = (opts, floor) => (opts.rooms ? opts.rooms(floor) : []);
function roomPick(ctx, opts, big = false) {
  const { el } = ctx.helpers, s = st(ctx);
  const sel = el("select", { class: "select", "data-rough": "room", style: big ? "font-size:16px;min-height:44px;max-width:100%" : "max-width:100%" });
  const also = el("div", { "data-rough": "room-also-row", style: "display:flex;gap:4px 12px;flex-wrap:wrap;align-items:center;margin:2px 0 6px;font-size:" + (big ? "16px" : "13px") + ";color:#cbd5e1" });
  const fillAlso = () => {
    const names = floorRoomKeys(opts, s.floor).filter(n => n !== s.room);
    s.also = (s.also || []).filter(n => names.includes(n));
    also.style.display = s.room && names.length ? "flex" : "none";
    // Up to the server's PICK_MAX rooms in all: at the limit the rest can't be ticked, and it says so.
    const full = s.also.length >= PICK_MAX - 1;
    also.replaceChildren(el("span", {}, t("It also covers:")), ...names.map(n => {
      const box = el("input", { type: "checkbox", "data-rough": "room-also", value: n });
      box.checked = s.also.includes(n);
      if (full && !box.checked) box.disabled = true;
      box.addEventListener("change", () => { s.also = box.checked ? [...new Set([...s.also, n])] : s.also.filter(x => x !== n); fillAlso(); if (walking(ctx)) _notePicks(s); });
      return el("label", { style: "display:inline-flex;gap:4px;align-items:center" }, [box, el("span", {}, n)]);
    }), ...(full ? [el("span", { "data-rough": "room-also-full", style: "color:#94a3b8" }, t("One scan covers up to {n} rooms.", { n: PICK_MAX }))] : []));
  };
  const refill = () => {
    const names = floorRoomKeys(opts, s.floor), ask = s.ask || {};
    if (!names.includes(s.room)) s.room = "";
    // Asked (readScan): the rooms the scan's label points to, then those that fit about as well, first; the best
    // marked. Never chosen for the person: "Let PadSpan work it out" stays as it was.
    const first = [...(ask.suggest || []), ...(ask.tie || [])].filter((n, i, a) => names.includes(n) && a.indexOf(n) === i);
    const order = [...first, ...names.filter(n => !first.includes(n))];
    sel.replaceChildren(...[["", t("Let PadSpan work it out")], ...order.map(n => [n, n === ask.suggested ? t("{room} (suggested)", { room: n }) : n])].map(([v, label]) => {
      const o = el("option", { value: v }, label);
      if (v === (s.room || "")) o.selected = true;
      return o;
    }));
    sel.value = s.room || "";
    fillAlso();
  };
  refill();
  sel.addEventListener("change", () => { s.room = sel.value; fillAlso(); if (walking(ctx)) _notePicks(s); });
  return { sel, refill, also };
}

/** The scan's file picker. No `accept`: an iPhone greys out a .usdz in Files when the list names extensions only. A .dxf
 *  goes down the same command, which reads it by its bytes (plan_file_import.parse_plan_file). */
function scanFile(ctx, opts) {
  const { el } = ctx.helpers, s = st(ctx);
  const file = el("input", { type: "file", "data-rough": "scan-file", style: (walking(ctx) ? "font-size:17px;padding:10px 0;" : "font-size:14px;") + "max-width:100%" });
  if (s.busy) file.disabled = true;
  file.addEventListener("change", () => readScan(ctx, opts, file.files && file.files[0]));
  return file;
}

// ── The walk-through (owner, 2026-11-16: "so my wife can be guided through this on her phone") ─────────────────────
// One step a screen, big buttons, nothing else of Mapping round it (maps.js shows only this while it runs). Opened by
// "Guide me step by step", or straight from a link: /padspan-ha?view=maps&guide=scan (panel.js).
// Its screens in the panel's language: a function, read when drawn (the count never changes).
export const walkSteps = () => [
  [t("Is this the right phone?"), [t("You need an iPhone 12 Pro or newer Pro model, or an iPad Pro from 2020 or newer. They have a LiDAR sensor: a small black dot beside the camera lenses."),
    t("A phone without it can't do this. Borrow one that has it, or close this and choose another way to get a plan.")]],
  [t("Get the scanning app"), [t("Install OpenPlan3D from the App Store. It is free."), t("Open it once and allow it to use the camera.")]],
  [t("Get the house ready"), [t("Open every door on this floor, and turn the lights on."), t("Charge the battery, and start at one end of the floor. You'll scan one room at a time; if the app lets you walk on into the next room, carry on.")]],
  [t("Scan the floor"), [t("In OpenPlan3D, press Start Scanning. Hold the phone upright and move slowly."),
    t("In each room, turn right round so the phone sees every wall from floor to ceiling. White lines appear on the walls it has found."),
    t("If the app lets you, walk through the doorway into the next room without stopping the scan."),
    t("When you're done, press Done or Finish in the app.")]],
  [t("Save the scan as a file"), [t("On the finished scan, press the ↑ button at the bottom right, then Export CAD Drawing (DXF)."),
    t("Choose \"Save to Files\", and remember where you put it (\"On My iPhone\" is fine)."),
    t("Then come back to PadSpan and give it the file.")]],
  [t("Give the scan to PadSpan"), [t("Choose which floor you scanned, then press the button below and pick the file you just saved.")]],
];
// The first screen names the phone (2026-12-13, the owner: "say it up front"): the signed-in person's own iPhones and
// iPads, from the Companion app registrations they made (padspan_ha/my_apple_devices; apple_models.py is the one table
// of which have LiDAR). Only a model known either way is named; one PadSpan can't tell keeps today's question.
/** The first screen's lines for `devs` [{name, model, model_name, lidar}]: {lines, none} (none: all known, none has it). */
export function lidarLines(devs) {
  const known = (devs || []).filter(d => d && (d.lidar === true || d.lidar === false));
  const named = (d) => {
    const model = d.model_name || d.model || "";
    return d.name && model && d.name !== model ? t("{name} ({model})", { name: d.name, model }) : (d.name || model);
  };
  const lines = known.map(d => d.lidar ? t("{phone} has LiDAR: it can scan the floor.", { phone: named(d) })
    : t("{phone} has no LiDAR, so it can't scan a room.", { phone: named(d) }));
  const none = known.length > 0 && known.length === (devs || []).length && known.every(d => d.lidar === false);
  // The title names what it means: PadSpan knows the devices this person signed in with, not the one in their hand.
  const title = !none ? "" : known.length === 1 ? t("{phone} can't scan a room", { phone: named(known[0]) })
    : t("None of your {n} iPhones and iPads can scan a room", { n: known.length });
  return { lines, none, title, anyNo: known.some(d => d.lidar === false) };
}
function _myDevices(ctx, s) {
  if (s.apple !== undefined || ctx.state.dataMode !== "live" || !ctx.actions.wsCall) return;
  s.apple = null;                                   // asked once a walk-through (and once for scanning first, below)
  Promise.resolve().then(() => ctx.actions.wsCall("padspan_ha/my_apple_devices", {})).then((r) => {
    s.apple = (r && Array.isArray(r.devices)) ? r.devices : [];
    const w = walking(ctx);
    if (w && s.apple.some(d => d.lidar === true)) once(ctx, "walk_lidar_yes");
    if (w && s.apple.some(d => d.lidar === false)) once(ctx, "walk_lidar_no");
    if (w && s.apple.some(d => d.lidar !== true && d.lidar !== false)) once(ctx, "walk_lidar_unknown");
    if (w ? s.walk === 0 && s.apple.length : s.apple.some(d => d.lidar === true)) redraw(ctx);
  }).catch(() => { s.apple = []; });
}
export const walking = (ctx) => { const s = ctx.state._roughPlan; return !!s && typeof s.walk === "number"; };
export const walkLink = () => `${(typeof location !== "undefined" && location.origin) || ""}/padspan-ha?view=maps&guide=scan`;
export function startWalk(ctx) { const s = st(ctx); dropAsked(s); Object.assign(s, { walk: 0, msg: "", made: null, apple: undefined, resume: false, room: "", also: [] }); tel(ctx, "walk"); redraw(ctx); }
const BIG = "font-size:16px;padding:12px 18px;min-height:48px";
/** "Another RoomPlan app works too": the line under the app's name, in the list's steps and the walk-through's. */
const ANOTHER_APP = () => t("Another RoomPlan app works too if it exports USDZ or RoomPlan JSON; a DXF works when its layers name the walls, as OpenPlan3D's and Polycam's do.");
/** The scanning app's App Store page, opened outside Home Assistant. */
function appLink(ctx, big) {
  return ctx.helpers.el("a", { href: SCAN_APP_URL, target: "_blank", rel: "noopener noreferrer", class: "btn inline", "data-rough": "app-link",
    style: (big ? BIG : "font-size:13px") + ";text-decoration:none" }, t("OpenPlan3D on the App Store"));
}

// ── Scanning first (2026-12-18, the owner: "use anything you learn here to improve the lidar functionality for users")
// PadSpan open on an iPhone or iPad whose signed-in person has one with LiDAR (padspan_ha/my_apple_devices): "Scan this
// room with your iPhone" heads the ways to a plan, and Mapping → Upload offers it for a floor with no plan. Nothing
// changes anywhere else: the devices are asked for only on an iPhone or iPad.
// The device is told by its user agent: an iPhone's and an iPad's say so, in the Home Assistant app too (its web view
// adds "Home Assistant/<version> (…) Mobile/HomeAssistant, like Safari" after WebKit's own, which names the device:
// home-assistant/iOS Sources/Shared/API/HAAPI.swift applicationNameForUserAgent). An iPad's Safari asks for the desktop
// site and says "Macintosh": a Mac has no touch screen, so touch points tell them apart.
/** Whether this page is on an iPhone or an iPad: "iPhone", "iPad", or "". */
export function appleHandheld(nav = globalThis.navigator) {
  const ua = String((nav && nav.userAgent) || "");
  if (/iPhone|iPod/.test(ua)) return "iPhone";
  return /iPad/.test(ua) || (/Macintosh/.test(ua) && Number(nav && nav.maxTouchPoints) > 1) ? "iPad" : "";
}
/** Scanning first: the house's own data, an administrator, not a wall screen, on an iPhone or iPad, and the signed-in
 *  person has one with LiDAR. Asks the server for their devices the first time (redraws when one has it). */
export function phoneFirst(ctx) {
  const state = ctx.state;
  if (state.dataMode !== "live" || state.kioskMode || ctx.hass?.user?.is_admin === false || !appleHandheld()) return false;
  const s = st(ctx);
  _myDevices(ctx, s);
  return Array.isArray(s.apple) && s.apple.some(d => d && d.lidar === true);
}
/** "Scan this room with your iPhone 14 Pro": the walk-through on the floor `opts.floorId()` (an outdoor one never: the
 *  walk-through then starts indoors, floorPick); null where it isn't offered. Names the person's device that has LiDAR
 *  (one of the kind in hand first), so it is clear which to use; nothing is said of the one in hand. */
export function phoneOffer(ctx, opts = {}) {
  if (!phoneFirst(ctx)) return null;
  const f = opts.floorId ? opts.floorId() : "", floor = isOutdoorFloorId(f) ? "" : f;
  const { el } = ctx.helpers, s = st(ctx), kind = appleHandheld();
  const lidar = s.apple.filter(d => d && d.lidar === true);
  const mine = lidar.find(d => String(d.model_name || d.model || "").startsWith(kind)) || lidar[0];
  once(ctx, "phone_first");
  const card = el("div", { "data-rough": "phone-first", style: "margin:6px 0 10px;padding:10px 12px;border:1px solid #2d6a4f;border-radius:8px;background:#0a1f14" });
  card.appendChild(btn(ctx, t("Scan this room with your {phone}", { phone: mine.model_name || kind }), () => {
    tel(ctx, "phone_first_go");
    if (floor) Object.assign(s, { floor, floorPicked: false });
    startWalk(ctx);
  }, { primary: true, attrs: { "data-rough": "phone-go", style: BIG } }));
  card.appendChild(MUTED(ctx, t("Its LiDAR measures the walls for you: nothing to draw or measure. A few minutes, step by step.")));
  return card;
}

// ── The way back (2026-12-18: back from the scanning app, the Home Assistant app had reopened on its own Overview, and
// the file picker was six taps away). Next pressed onto "Get the scanning app", or onto "Scan the floor" or a screen
// after it, the walk-through notes in this browser that the person may be away in the App Store or the scanning app,
// with its screen and the floor chosen: PadSpan opened again with no link (panel.js), or by the walk-through's own link,
// lands on the screen after the app's, or from scanning on, on its last screen, the file. Only on an iPhone or iPad (the
// device that scans; a computer previewing the guide keeps nothing), and only when Next is pressed: a screen drawn
// again, or picked up from the note, never writes it, so it holds RESUME_MS from that press and no longer. localStorage,
// not sessionStorage: the Home Assistant app may be closed while it is in the background, and its web view starts a new
// session. Forgotten when the scan is in or the walk-through (or its "needs an administrator" screen) is closed.
export const RESUME_KEY = "padspan_scan_walk";
export const RESUME_MS = 2 * 3600 * 1000;
const RESUME_APP = 1, RESUME_FROM = 3;                   // the walk-through's "Get the scanning app" and "Scan the floor"
function _remember(s) {
  if (!appleHandheld()) return;
  try { localStorage.setItem(RESUME_KEY, JSON.stringify({ step: s.walk, floor: s.floor || "", room: s.room || "", also: s.also || [], until: Date.now() + RESUME_MS })); } catch (_e) { /* this page only */ }
}
/** The floor and room picked in the walk-through, into the note if there is one: its time as it was (a press, but no
 *  step). */
function _notePicks(s) {
  const n = resumeNote();
  if (n) try { localStorage.setItem(RESUME_KEY, JSON.stringify({ ...n, floor: s.floor || "", room: s.room || "", also: s.also || [] })); } catch (_e) { /* this page only */ }
}
function _forget() { try { localStorage.removeItem(RESUME_KEY); } catch (_e) { /* nothing kept */ } }
export const forgetNote = _forget;
/** The note while it holds, {step, floor, until}, or null. */
export function resumeNote() {
  try {
    const n = JSON.parse(localStorage.getItem(RESUME_KEY) || "null");
    return n && typeof n === "object" && Number(n.until) > Date.now() ? n : null;
  } catch (_e) { return null; }
}

/** The walk-through's screen. `opts`: toBase64(file), floors [[id, name]], onMade(map) (see the plan), onClose(). */
export function walk(ctx, opts) {
  const { el } = ctx.helpers, s = st(ctx), steps = walkSteps(), n = steps.length;
  const card = el("div", { class: "card", "data-rough": "walk", style: "max-width:560px;margin:0 auto" });
  const close = () => { if (s.walk < n) tel(ctx, "walk_closed"); _forget(); dropAsked(s); Object.assign(s, { walk: null, made: null, msg: "" }); opts.onClose(); };
  if (s.linked) { s.linked = false; tel(ctx, "walk"); tel(ctx, "walk_link"); }       // opened by its address (panel.js)
  // Back from the App Store or the scanning app (panel.js sets `resume` on opening, and with the link): the screen after
  // the app's, or straight to the file, on the floor chosen before. Without a note, the link starts at the first screen.
  if (s.resume) {
    s.resume = false;
    const note = resumeNote();
    if (note && s.walk < n) {
      s.walk = Number(note.step) === RESUME_APP ? RESUME_APP + 1 : n - 1;
      if (note.floor) s.floor = note.floor;
      if (note.room) s.room = note.room;
      if (Array.isArray(note.also)) s.also = note.also.filter(n => typeof n === "string");
      once(ctx, "walk_resumed");
    }
  }
  if (s.walk > 0 && s.walk < n) once(ctx, "walk_" + (s.walk + 1));
  if (s.walk >= n) {                                      // the scan is in
    const made = s.made || {};
    once(ctx, "walk_done");
    card.appendChild(el("div", { class: "h2", "data-rough": "walk-done", style: "font-size:20px" }, t("Done: the plan is drawn")));
    card.appendChild(P(ctx, (made.walls ? tn(made.walls, "PadSpan read 1 wall from the scan and drew this floor's plan to scale. Nothing needs measuring.", "PadSpan read {n} walls from the scan and drew this floor's plan to scale. Nothing needs measuring.")
      : t("PadSpan read the walls from the scan and drew this floor's plan to scale. Nothing needs measuring.")) + (made.where || ""), "font-size:16px;line-height:1.6"));
    card.appendChild(P(ctx, t("Next, the rooms are drawn on it and the receivers placed. That is easier on a computer or a tablet than on a phone."), "font-size:16px;line-height:1.6"));
    card.appendChild(row(ctx, [btn(ctx, t("See the plan"), () => { const id = made.id; close(); if (id) opts.onMade({ id }); }, { primary: true, attrs: { "data-rough": "walk-see", style: BIG } }),
      btn(ctx, t("Scan another floor"), () => { tel(ctx, "walk_again"); _once.delete("walk_done"); dropAsked(s); Object.assign(s, { walk: 2, made: null, msg: "", room: "", also: [] }); redraw(ctx); }, { attrs: { "data-rough": "walk-again", style: BIG } })]));
    return card;
  }
  let [title, lines] = steps[s.walk];
  let otherWays = false;
  if (s.walk === 0) {
    _myDevices(ctx, s);
    const mine = lidarLines(s.apple);
    // None of this person's phones has LiDAR: said plainly, with the other ways. Some has, or can't be told: named,
    // above today's question.
    if (mine.none) { title = mine.title; lines = [...mine.lines, t("Borrow an iPhone or iPad Pro that has LiDAR (iPhone 12 Pro or newer Pro, iPad Pro 2020 or newer), or get a plan another way.")]; }
    else if (mine.lines.length) lines = [...mine.lines, ...lines];
    otherWays = mine.anyNo;
  }
  card.appendChild(el("div", { style: "font-size:13px;color:#52b788;font-weight:700;margin-bottom:4px", "data-rough": "walk-step" }, t("Scan a floor with an iPhone or iPad · step {i} of {n}", { i: s.walk + 1, n })));
  card.appendChild(el("div", { class: "h2", style: "font-size:20px", "data-rough": "walk-title" }, title));
  for (const line of lines) card.appendChild(P(ctx, line, "font-size:16px;line-height:1.6"));
  if (s.walk === 1) { card.appendChild(row(ctx, [appLink(ctx, true)])); card.appendChild(P(ctx, ANOTHER_APP(), "font-size:15px;color:#94a3b8")); }
  if (otherWays) card.appendChild(row(ctx, [btn(ctx, t("Other ways to get a plan"), () => {
    tel(ctx, "walk_other_ways"); s.open = true; s.kind = null; close(); if (opts.onOtherWays) opts.onOtherWays();
  }, { attrs: { "data-rough": "walk-other-ways", style: BIG } })]));
  if (s.walk === n - 1) {
    let rp = null;
    card.appendChild(row(ctx, [el("span", { style: "font-size:16px;color:#cbd5e1" }, t("The floor you scanned:")), floorPick(ctx, opts, true, true, () => rp.refill())]));
    rp = roomPick(ctx, opts, true);
    card.appendChild(row(ctx, [el("span", { style: "font-size:16px;color:#cbd5e1" }, t("The room, if you know it:")), rp.sel]));
    card.appendChild(rp.also);
    { const asked = storeyAsked(ctx, opts, true); if (asked) card.appendChild(asked); }
    { const asked = roomAsked(ctx, opts, true); if (asked) card.appendChild(asked); }
    { const unit = scanUnit(ctx, opts, true); if (unit) card.appendChild(unit); }
    card.appendChild(row(ctx, [el("span", { style: "font-size:16px;color:#cbd5e1" }, s.busy ? t("Reading the scan…") : t("The scan file:")), scanFile(ctx, opts)]));
    if (s.msg) card.appendChild(P(ctx, s.msg + (s.refused === "need_size" || ROOM_REFUSED.has(s.refused) ? "" : " " + t("Check it is the DXF or USDZ file the scanning app saved, and try again.")), "color:#f59e0b;font-size:15px"));
  }
  card.appendChild(row(ctx, [
    ...(s.walk > 0 ? [btn(ctx, t("← Back"), () => { s.walk -= 1; s.msg = ""; redraw(ctx); }, { disabled: s.busy, attrs: { "data-rough": "walk-back", style: BIG } })] : []),
    ...(s.walk < n - 1 ? [btn(ctx, t("Next →"), () => {
      s.walk += 1;
      if (s.walk === RESUME_APP || s.walk >= RESUME_FROM) _remember(s);
      redraw(ctx);
    }, { primary: true, attrs: { "data-rough": "walk-next", style: BIG } })] : []),
    btn(ctx, t("Close"), close, { disabled: s.busy, attrs: { "data-rough": "walk-close", style: BIG } })], "margin-top:16px"));
  return card;
}

function body(ctx, kind, opts) {
  const { el } = ctx.helpers, s = st(ctx);
  const wrap = el("div", { "data-rough": "steps-" + kind, style: "margin:4px 0 10px 4px" });
  const ol = el("ol", { style: "margin:4px 0 8px 18px;padding:0;font-size:13px;color:#cbd5e1;line-height:1.55" });
  for (const step of STEPS()[kind]) ol.appendChild(el("li", { style: "margin:3px 0" }, step));
  wrap.appendChild(ol);
  if (kind === "scan") { wrap.appendChild(row(ctx, [appLink(ctx, false)], "margin:0 0 4px")); wrap.appendChild(MUTED(ctx, ANOTHER_APP())); }
  // The robot vacuum's way without the Robot vacuum add-on (maps.js _vacuumNeeds): what it needs, said here too.
  if (kind === "vacuum" && opts && opts.vacuumNeeds) {
    wrap.appendChild(el("div", { "data-rough": "vacuum-addon", style: "font-size:12px;color:#fbbf24;margin:0 0 8px" }, opts.vacuumNeeds));
    if (typeof opts.onVacuumOffer === "function") opts.onVacuumOffer();     // the usage report's add-on funnel
  }
  if (kind === "scan") {
    let rp = null;
    wrap.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, t("Which floor is it?")), floorPick(ctx, opts, false, true, () => rp.refill())]));
    rp = roomPick(ctx, opts);
    wrap.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, t("Which room is it?")), rp.sel]));
    wrap.appendChild(rp.also);
    { const asked = storeyAsked(ctx, opts); if (asked) wrap.appendChild(asked); }
    { const asked = roomAsked(ctx, opts); if (asked) wrap.appendChild(asked); }
    { const unit = scanUnit(ctx, opts); if (unit) wrap.appendChild(unit); }
    wrap.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, s.busy ? t("Reading the scan…") : t("The scan file (.dxf, .usdz or .json):")), scanFile(ctx, opts)]));
    // The person holding the phone may not be the one at this screen: the same steps one at a time, made for a phone.
    const hand = el("div", { "data-rough": "phone", style: "margin-top:10px;padding:8px 10px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
    hand.appendChild(el("div", { style: "font-size:13px;color:#e2e8f0;font-weight:600" }, t("Is someone else doing the scan, or are you on the phone now?")));
    hand.appendChild(row(ctx, [btn(ctx, t("Guide me step by step"), () => startWalk(ctx), { attrs: { "data-rough": "walk-go" } }),
      MUTED(ctx, t("The same steps, one a screen, with big buttons: made for the phone."))]));
    const addr = el("input", { type: "text", readonly: "readonly", "data-rough": "walk-link", value: walkLink(),
      style: "flex:1 1 260px;min-width:0;background:#0a150e;border:1px solid #2d5a3d;border-radius:6px;color:#e2e8f0;padding:4px 8px;font-size:12px" });
    addr.value = walkLink();
    addr.addEventListener("focus", () => { if (addr.select) addr.select(); });
    hand.appendChild(MUTED(ctx, t("To open the guide on their phone, send them this address. It opens in the Home Assistant app or a browser signed in to this house:")));
    hand.appendChild(row(ctx, [addr, btn(ctx, t("Copy"), () => { try { navigator.clipboard.writeText(walkLink()).then(() => ctx.toast && ctx.toast(t("Address copied"))).catch(() => {}); } catch (_e) { if (addr.select) addr.select(); } },
      { attrs: { "data-rough": "walk-copy" } })], "margin:4px 0"));
    // Where scanning comes first (phoneFirst) they are on the phone, and the list starts with its guide: the question
    // is a small link, for when the device with LiDAR is someone else's (review 2026-12-20).
    if (!phoneFirst(ctx) || s.sendGuide) wrap.appendChild(hand);
    else wrap.appendChild(row(ctx, [btn(ctx, t("Someone else doing the scan? Send them the guide"), () => { s.sendGuide = true; redraw(ctx); },
      { attrs: { "data-rough": "send-guide", style: "font-size:12px;padding:2px 8px" } })], "margin-top:8px"));
  } else if (kind === "file") {
    wrap.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, t("Which floor is it?")), floorPick(ctx, opts)]));
    const side = el("div", { style: "max-width:520px" });
    PM.lengthField(ctx, side, s.fileAcross || "", { busy: s.busy, onInput: (v) => { s.fileAcross = v; }, key: "file-across",
      label: t("Only for a file with no unit (Easy Floorplan, some DXF): the drawing's width, outside wall to outside wall. Leave it empty otherwise.") });
    wrap.appendChild(side);
    wrap.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, s.busy ? t("Reading the file…") : t("The plan file (.yaml, .dxf, .fml or .zip):")), planFile(ctx, opts)]));
    // Spatial Context, where Home Assistant has it: the floor chosen above, read from it (readSpatialContext).
    if (hasSpatialContext(ctx)) {
      wrap.appendChild(row(ctx, [btn(ctx, s.busy ? (!s.file || s.file.sc ? t("Reading Spatial Context…") : t("Reading the file…")) : t("Read it from Spatial Context"), () => { if (!s.busy) readSpatialContext(ctx, opts); },
        { disabled: s.busy, attrs: { "data-rough": "spatial-context" } }),
        MUTED(ctx, t("Spatial Context is in this Home Assistant: the floor chosen above, as traced there."))]));
    }
    if (Array.isArray(s.levels) && s.levels.length && s.file) {
      wrap.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#e2e8f0" }, s.levelsWhy === "sc_floor"
        ? t("Spatial Context has no layout for the floor chosen above. Which of its floors is it?")
        : t("This file has several floors. Which one is the floor chosen above?")),
        ...s.levels.map(lv => btn(ctx, storeyName(ctx, lv), () => { if (!s.busy) readFile(ctx, opts, lv.id); }, { disabled: s.busy, attrs: { "data-rough": "file-level" } }))]));
    }
  } else if (kind === "sketch") {
    wrap.appendChild(row(ctx, [btn(ctx, t("I have my sketch: upload it"), () => { tel(ctx, "sketch_upload"); s.open = false; opts.onSketch(); }, { attrs: { "data-rough": "sketch-go" } })]));
  } else if (kind === "blank") {
    const side = el("div", { style: "max-width:420px" });
    PM.lengthField(ctx, side, s.across, { busy: s.busy, onInput: (t) => { s.across = t; }, key: "blank-across", label: t("The floor's width, across:") });
    PM.lengthField(ctx, side, s.down, { busy: s.busy, onInput: (t) => { s.down = t; }, key: "blank-down", label: t("Its depth, front to back:") });
    wrap.appendChild(side);
    wrap.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, t("Which floor is it?")), floorPick(ctx, opts)]));
    wrap.appendChild(row(ctx, [btn(ctx, s.busy ? t("Making it…") : t("Make the blank floor"), () => { if (!s.busy) makeBlank(ctx, opts); }, { primary: true, disabled: s.busy, attrs: { "data-rough": "blank-go" } })]));
  }
  if (s.msg && s.kind === kind) wrap.appendChild(P(ctx, s.msg, "color:#f59e0b"));
  if (kind === "file" && s.fileUnit && s.file) {
    const u = s.fileUnit, box = unitBox(ctx, u.key, () => readFile(ctx, opts, u.level, { unit: true, fix: u.key }),
      u.only ? null : () => readFile(ctx, opts, u.level, { unit: true }));
    if (box) wrap.appendChild(box);
  }
  return wrap;
}

/** The ways to a plan, each with its steps (one open at a time). */
export function render(ctx, opts) {
  const { el } = ctx.helpers, s = st(ctx);
  const card = el("div", { "data-rough": "card", style: "margin:4px 0 14px;padding:10px 12px;border:1px solid #1a4228;border-radius:8px;background:#0a1a12" });
  card.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#e2e8f0" }, t("Ways to get a floor plan")));
  card.appendChild(P(ctx, t("PadSpan needs a plan of each floor to place rooms and receivers on. It doesn't have to be an architect's drawing.") + " " +
    t("Take the first of these you can; the further down the list, the rougher the plan.")));
  { const first = phoneOffer(ctx, opts); if (first) card.appendChild(first); }
  for (const kind of KINDS) {
    if (kind === "vacuum" && !opts.vacuumOn && ctx.state.complexity === "basic") continue;      // Basic has no Settings → Features to send them to
    const [title, why] = TITLES()[kind], open = s.kind === kind;
    const head = el("button", { class: "btn inline" + (open ? " primary" : ""), "data-rough": "kind-" + kind, style: "font-size:13px;text-align:left" }, title);
    head.addEventListener("click", () => { s.kind = open ? null : kind; s.msg = ""; dropAsked(s); if (!open) tel(ctx, kind); redraw(ctx); });
    card.appendChild(el("div", { style: "display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin:8px 0 2px;border-top:1px solid #12301f;padding-top:8px" },
      [head, el("span", { style: "font-size:12px;color:#94a3b8" }, why)]));
    if (open) card.appendChild(body(ctx, kind, opts));
  }
  card.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;margin-top:10px;border-top:1px solid #12301f;padding-top:8px" },
    t("Have a picture now? Upload it with the form below.")));
  return card;
}

// ── Start with a rough house from your Home Assistant rooms (the owner's gap pick 1, 2026-11-23; starter_house.py) ──
// No drawing at all: one box room per Home Assistant area, on a blank floor (the "blank" way above, made for each floor
// that has no plan and no rooms yet), named as its area and sized from its devices. Offered at the top of Setup and on
// Mapping's empty Library while the house has no rooms; a preview of what it will make (padspan_ha/maps_starter_house,
// dry_run), then one confirm. Never by itself, nothing for a house that has rooms, free.
// Afterwards the plan it made says it is a rough start (starterNote), with the two ways on: reshape the boxes (Mapping →
// Layout; in Basic the Setup Wizard's rooms step, drawn over the box), or upload a real plan of the floor and trace the
// rooms on it. Either way "Put it on the map" (wizard_build.js) puts the traced outline in place of the box, under the
// same name, so the room keeps its Home Assistant area. Counted as words only (telemetry.STARTER_HOUSE_WORDS).
const starterTel = (ctx, w) => { if (ctx.state.dataMode === "live" && ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("starter_house:" + w); };
const sst = (ctx) => ctx.state._starter || (ctx.state._starter = { busy: false, preview: null, msg: "", to: "" });
let _starterSeen = false;
export function _resetStarter() { _starterSeen = false; }      // a test's new page

/** A plan the starter house made. */
export const isStarter = (m) => !!(m && m.starter && typeof m.starter === "object");

/** Whether to offer it: the house's own data, an administrator, not a wall screen, and no rooms drawn anywhere yet. */
export function starterOffered(ctx) {
  const st = ctx.state;
  return st.dataMode === "live" && !st.kioskMode && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === false) && !hasAnyRooms(st);
}

const _names = (xs) => xs.length > 6 ? t("{names} and {more} more", { names: xs.slice(0, 6).join(", "), more: xs.length - 6 }) : xs.join(", ");
// Why an area gets no box (starter_house.SKIPPED), each as a sentence with the rooms in it.
const SKIP_WORDS = () => ({
  drawn: (n) => t("Already drawn, left as they are: {names}.", { names: n }),
  floor_has_plan: (n) => t("On a floor that already has a plan or rooms, so draw them there: {names}.", { names: n }),
  outdoor: (n) => t("Outdoors, left out: {names}.", { names: n }),
  too_big: (n) => t("Too many rooms for one floor, left out: {names}.", { names: n }),
  no_floor: (n) => t("No indoor floor to put them on: {names}.", { names: n }),
});

async function starterAsk(ctx, dry) {
  const s = sst(ctx);
  s.busy = true; s.msg = ""; redraw(ctx);
  let r;
  try {
    r = await ctx.actions.callWS({ type: "padspan_ha/maps_starter_house", dry_run: dry, ...(s.to ? { no_floor_to: s.to } : {}),
      ...(dry ? {} : { label: t("rough start") }) });
  } catch (e) { r = { ok: false, error: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  s.busy = false;
  return r || { ok: false };
}

async function starterPreview(ctx) {
  const s = sst(ctx), r = await starterAsk(ctx, true);
  if (r.error) { s.msg = r.error; redraw(ctx); return; }
  s.preview = r;
  if (r.no_floor && r.no_floor.to && !s.to) s.to = r.no_floor.to;
  starterTel(ctx, r.ok ? "previewed" : "nothing");
  redraw(ctx);
}

async function starterMake(ctx, opts) {
  const s = sst(ctx), r = await starterAsk(ctx, false);
  if (r.error || !r.ok) {
    s.msg = r.error || t("Nothing was made: every floor has a plan or rooms now.");
    if (!r.error) s.preview = r;
    redraw(ctx);
    return;
  }
  Object.assign(s, { preview: null, msg: "", to: "" });
  const made = (r.rooms || []).length;
  if (ctx.toast) ctx.toast(tn(made, "Rough house made: 1 room on the map.", "Rough house made: {n} rooms on the map.") + " " + t("Reshape them, or upload a real plan, whenever you like."));
  if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
  if (ctx.actions.mapsRefresh) await Promise.resolve(ctx.actions.mapsRefresh()).catch(() => {});
  if (opts && opts.onMade) await opts.onMade(r.maps || []);
  redraw(ctx);
}

/** What the preview says it will make, and the one confirm. */
function starterPreviewBox(ctx, opts, p) {
  const { el } = ctx.helpers, s = sst(ctx);
  const box = el("div", { "data-starter": "preview", style: "margin-top:8px;padding:8px 10px;border:1px solid #2d6a4f;border-radius:8px;background:#071510" });
  if (!p.ok) {
    box.appendChild(P(ctx, t("Nothing to make: every floor already has a floor plan or rooms."), "color:#f59e0b"));
  } else {
    box.appendChild(el("div", { style: "font-weight:600;font-size:13px;color:#e2e8f0" }, t("This is what it will make:")));
    const ul = el("ul", { style: "margin:4px 0 6px 18px;padding:0;font-size:13px;color:#cbd5e1;line-height:1.55" });
    for (const f of p.floors || []) {
      ul.appendChild(el("li", { "data-starter": "floor" }, tn(f.rooms.length, "{floor}: a blank floor with 1 room ({names})", "{floor}: a blank floor with {n} rooms ({names})",
        { floor: f.name, names: _names(f.rooms.map(r => r.name)) })));
    }
    box.appendChild(ul);
    box.appendChild(MUTED(ctx, t("Each room is a square box named as its Home Assistant area: 3.5 m, bigger where the area has many devices. Your devices show in their rooms at once.")));
    const nf = (p.no_floor && p.no_floor.rooms) || [];
    if (nf.length && (p.choices || []).length) {
      const sel = el("select", { class: "select", "data-starter": "no-floor", style: "max-width:100%" });
      for (const [id, name] of p.choices) { const o = el("option", { value: id }, name); if (id === (s.to || p.no_floor.to)) o.selected = true; sel.appendChild(o); }
      sel.addEventListener("change", () => { s.to = sel.value; starterPreview(ctx); });
      box.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, tn(nf.length, "{names} has no floor in Home Assistant. Put it on:", "{names} have no floor in Home Assistant. Put them on:", { names: _names(nf) })), sel]));
    }
  }
  const by = {};
  for (const x of p.skipped || []) (by[x.why] = by[x.why] || []).push(x.room);
  for (const [why, rooms] of Object.entries(by)) {
    const say = SKIP_WORDS()[why];
    if (say) box.appendChild(MUTED(ctx, say(_names(rooms))));
  }
  box.appendChild(row(ctx, [
    ...(p.ok ? [btn(ctx, s.busy ? t("Making it…") : t("Make the rough house"), () => { if (!s.busy) starterMake(ctx, opts); }, { primary: true, disabled: s.busy, attrs: { "data-starter": "make" } })] : []),
    btn(ctx, t("Cancel"), () => { Object.assign(s, { preview: null, msg: "", to: "" }); redraw(ctx); }, { disabled: s.busy, attrs: { "data-starter": "cancel" } }),
  ]));
  return box;
}

/** "Start with a rough house from your Home Assistant rooms": the offer, its preview and its confirm; null where it isn't
 *  offered (starterOffered). opts.onMade(maps): the plans it made, after the house was read again. */
export function starterOffer(ctx, opts = {}) {
  if (!starterOffered(ctx)) return null;
  const { el } = ctx.helpers, s = sst(ctx);
  if (!_starterSeen) { _starterSeen = true; starterTel(ctx, "offered"); }
  const card = el("div", { "data-starter": "offer", style: "margin:0 0 12px;padding:10px 12px;border:1px solid #2d6a4f;border-radius:8px;background:#0a1f14;text-align:left" });
  card.appendChild(el("div", { style: "font-weight:700;font-size:14px;color:#a7f3d0" }, t("Start with a rough house from your Home Assistant rooms")));
  card.appendChild(P(ctx, t("No drawing needed: PadSpan puts one box for each Home Assistant area on its floor, so every room is on the map in a minute. It is a rough start: drag and resize the boxes later, or upload a real plan and trace over it.")));
  if (s.preview) card.appendChild(starterPreviewBox(ctx, opts, s.preview));
  else card.appendChild(row(ctx, [btn(ctx, s.busy ? t("Reading your Home Assistant rooms…") : t("Show what it will make"), () => { if (!s.busy) starterPreview(ctx); },
    { primary: true, disabled: s.busy, attrs: { "data-starter": "preview-go" } })]));
  if (s.msg) card.appendChild(P(ctx, s.msg, "color:#f59e0b"));
  return card;
}

/** The rough-start note on a plan the starter house made: how many boxes are still boxes, and the two ways on. null for
 *  any other plan. opts: reshape() (where the boxes are reshaped from here; none: not offered), upload() (Upload, on this
 *  plan's floor; none: not offered), drawHere (the plan editor: how to draw a room over its box). */
export function starterNote(ctx, map, opts = {}) {
  if (!isStarter(map)) return null;
  const { el } = ctx.helpers, boxes = starterBoxes(ctx.state);
  const left = Object.keys((map.starter && map.starter.rooms) || {}).filter(r => boxes[r]).length;
  const note = el("div", { "data-starter": "note", style: "margin:6px 0;padding:6px 10px;border:1px dashed #2d6a4f;border-radius:8px;background:#071510;font-size:12px;color:#cbd5e1;line-height:1.5" });
  note.appendChild(el("div", {}, left
    ? tn(left, "Rough start: 1 room on this floor is still a box made from your Home Assistant rooms.", "Rough start: {n} rooms on this floor are still boxes made from your Home Assistant rooms.") + " " +
      t("Drag and resize them, or upload a real plan of this floor and trace the rooms on it: each room you trace and put on the map takes the place of its box, and keeps its Home Assistant area.")
    : t("Rough start: a blank floor made from your Home Assistant rooms. Upload a real plan of this floor whenever you have one.")));
  if (opts.drawHere && left) note.appendChild(el("div", { style: "color:#94a3b8;margin-top:2px" },
    t("To redraw a box here: choose its room and click its corners over the dashed box. \"Put it on the map\" (the Setup Wizard's last step, or the Rooms page) then puts your outline in its place.")));
  const kids = [];
  if (opts.reshape && left) kids.push(btn(ctx, t("Reshape the rooms"), () => { starterTel(ctx, "reshape"); opts.reshape(); }, { attrs: { "data-starter": "reshape" } }));
  if (opts.upload) kids.push(btn(ctx, t("Upload a plan of this floor"), () => { starterTel(ctx, "upload"); opts.upload(); }, { attrs: { "data-starter": "upload" } }));
  if (kids.length) note.appendChild(row(ctx, kids, "margin:4px 0 0"));
  return note;
}
