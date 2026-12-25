// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md): the house read
// from the map people already drew, as plain numbers. Floors at their real
// heights, the rooms, walls derived from the room outlines with the barriers
// spliced in, the whole-house cut-away rule, the quality pick, and every
// light's fixture by its Atlas shape. Nothing here imports three.js: the 3D
// view (live_aboard.js) turns this into meshes, and the tests run it under
// node.
//
// Coordinates are PadSpan's: plan metres (x_m, y_m) on a floor, heights in
// metres above that floor's walking surface. The 3D view puts plan (x, y) at
// world (x, ·, y), so plan x runs right and plan y down, as on the flat plan.
// Nothing here writes anything: the map, the rooms, the walls and the light
// positions are read, never changed.
//
// The live parts (part B) read the house's states the way the flat Atlas
// does, with the Atlas's own functions wherever it has one: a linked door,
// window or lock (barrierNoReading and the barrier pass), motion and air
// (the Motion · Air colours and timing), and the readouts (stateWordOf).

// What is not the 3D view's own (the panel's modules: its words, the Atlas's code, the cards it shares) is asked for
// under the page's stamp, never this view's &retry=n: after a failed download only the 3D view's own files are
// asked for again, and the page keeps one copy of the rest (lights_map.js _laLoad).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { isOutdoorFloorId, offsetPolygonInward, barrierNoReading, fabricFrame, floorIdAtLevel, floorNameAtLevel } =
  await import(`./iso_lights.js${_shared}`);
const { deviceClassOf, airQualityBadness, HUMIDITY_BORDER, AIR_BORDER, MOTION_PULSE: MOTION_BLUE, isWledLight, isPartitionLight, openingOpen,
        readingFresh, READING_FRESH_MS } =
  await import(`./light_codes.js${_shared}`);
// The shared Atlas card's readings: the state words, which floors share a
// plate, and which sensors read backwards.
const { stateWordOf, floorIdsOnSlab, doorInvertOf, isFixture } =
  await import(`./lights_map.js${_shared}`);
const { roomColor } =
  await import(`./room_color.js${_shared}`);
// Doors: which way one swings, shared with the flat Atlas (door_types.js).
// isGlass: what a wall is made of (wall_materials.js, through door_types.js): glass, clear or low-E, is a window.
const { doorSwing, isGlass } = await import(`./door_types.js${_shared}`)
  .catch(() => import(`./door_types.js${new URL(import.meta.url).search}`));
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => ({ t: _fill }));
// Which way north is (settings.fabric_bearing_deg, y-down): the one source.
const COMPASS = await import(`./fabric_compass.js${new URL(import.meta.url).search}`);
// The 3D editor's rules: the defaults and the limits a door, a window and a
// device are drawn within are theirs (the editor's sliders offer the same).
const DRAFT = await import(`./live_aboard_draft.js${new URL(import.meta.url).search}`);
// Where a strip or a string of lights really goes (the Strip tool's runs), as numbers.
const RUNS = await import(`./live_aboard_runs.js${new URL(import.meta.url).search}`);
// The ⋯ list's words for the usage report (it imports nothing itself).
const SHOW = await import(`./live_aboard_show.js${new URL(import.meta.url).search}`);
// Which rooms are outdoors, covered or open (outdoor_space.js outdoorKind: a
// room on an indoor floor that is outdoors has no walls, a rail if raised),
// and an outdoor room's surface. It imports nothing itself.
const SURF = await import(`./outdoor_space.js${_shared}`)
  .catch(() => import(`./outdoor_space.js${new URL(import.meta.url).search}`));
// Floors and walls chosen in Furnish (live_aboard_finish.js): its report words. It imports nothing itself.
const FIN = await import(`./live_aboard_finish.js${new URL(import.meta.url).search}`);
export const { normBearing, fabricCompass, bearingOfNorth, compassDir, northArrowDeg } = COMPASS;
// Reduced motion: the panel's one check (iso_motion.js prefersStill, the OS's prefers-reduced-motion), here for
// the 3D view and its layers, which import this file. It imports nothing itself.
export const { prefersStill } = await import(`./iso_motion.js${_shared}`)
  .catch(() => import(`./iso_motion.js${new URL(import.meta.url).search}`));

// ── The usage report's words (telemetry.py HOUSE3D_EVENTS holds the same) ────
// house3d_opened: the 3D view showed on a screen. house3d_fallback:<kind>: it
// could not, and the flat Atlas showed instead. Counted once per page load per
// name, and only ever while the feature is on (the host passes no sender
// otherwise). Words only: never an entity id, a room or a floor. load (the
// graphics review's G4): the view's own files never arrived (lights_map.js
// _laLoad), so error is the view's guard alone (failOn).
export const HOUSE3D_FALLBACK_KINDS = ["no_webgl", "slow_gpu", "context_lost", "error", "load"];
// house3d_gfx_off:<word> (2026-12-20, sent by lights_map.js itself, once per page load each): the "graphics switched
// off" line (no WebGL2 in a browser that drew Live Aboard before) shown, and the graphics back by the re-check on a
// page load (back_auto) or after a tap on it (back_tap).
export const GFX_OFF_WORDS = ["shown", "back_auto", "back_tap"];
// house3d_wet_window: a window showed open while it rains or snows (the alert
// below the Motion chip), once per page load. house3d_wall_capped: a wall
// stopped under a floor above it, or a needle-thin stretch kept low
// (settleWalls), once per page load.
// house3d_fallback_size:<band> (0.38.193): beside each fallback, how many rooms
// the house has (telemetry.HOUSE_SIZE_BANDS).
// house3d_wall_draw:<kind>: how a wall screen ended up drawing, once per page
// load: high (every pixel, always), high_still (every pixel, less while the
// camera moves), high_capped (about 1440p's worth, always) or low.
export const HOUSE_SIZE_BANDS = ["lt20", "20_60", "60_150", "gt150"];
// Stairs (0.38.194, live_aboard.js countStairs): drawn, how they come out,
// what they reach, their shapes and styles (telemetry.STAIR_USE_EVENTS).
export const STAIR_SHAPES = ["straight", "l", "u", "l2", "l3"];
export const STAIR_STYLES = ["closed", "open", "treads", "floating"];
export const STAIR_USE_EVENTS = ["stairs_drawn", ...["all_ok", "some_landing", "some_nofloor"].map(k => `stairs_outcome:${k}`),
  "stairs_reach:split_level", "stairs_reach:within", ...STAIR_SHAPES.map(k => `stairs_shape:${k}`), ...STAIR_STYLES.map(k => `stairs_style:${k}`)];
export const WALL_DRAW_KINDS = ["high", "high_still", "high_capped", "low"];
// The ⋯ list (live_aboard_show.js SHOW_EVENTS, 2026-11-07): opened, each line
// hidden or shown again, a "not set up" line seen and followed, sent to where
// people or tags are switched on, Back to house defaults. Counts only.
export const SHOW_EVENTS = SHOW.SHOW_EVENTS;
// The Look and the rooms (2026-11-19, live_aboard.js), each time: a Look picked in Views ▾ by its kind only (Classic,
// Studio, a Showcase theme, By the sun turned on; never which theme), a room gone to from Rooms ▾ or a room chip,
// and a room set placed in Furnish (live_aboard_furnish.js). Never a room's or a theme's name.
// Floors and walls (2026-11-24, live_aboard_finish.js FINISH_EVENTS): a floor chosen by its material, a room's walls,
// one wall, a floor's outside walls, and a house drawn with any of it (once per page load). Never which or where.
export const LOOK_KINDS = ["classic", "studio", "theme", "sun"];
export const ROOM_WAYS = ["list", "chip"];
// Walk-through (live_aboard_walk.js, 2026-11-24): a walk started (each time), and once per page load each way
// of moving in one: the keys, the stick, a drag to look, and stairs taken to another floor. Never where.
export const WALK_WAYS = ["start", "keys", "stick", "drag", "stairs"];
// Furniture from the robot vacuum's map (2026-11-30, live_aboard_furnish.js; telemetry.py HOUSE3D_ROBOT_EVENTS): the
// Robot map shown, a shape placed as a kind (by its kind only; an island its own word, any other kind "other"), the
// plain ones placed in one step, a shape forgotten, a piece sized to one, and a Save that kept one. Never where.
export const ROBOT_KINDS = ["bed", "sofa", "table", "chair", "desk", "dresser", "nightstand", "wardrobe", "shelf", "base_cabinet",
  "bath", "wc", "fridge", "washer", "tv", "plant", "bench", "ottoman", "island", "rug", "other"];
export const ROBOT_EVENTS = [...["shown", "plain", "dismissed", "sized", "saved", "openings", "built"].map(w => `house3d_robot:${w}`),
  ...ROBOT_KINDS.map(k => `house3d_robot:picked:${k}`)];
// "Where your house is" (2026-12-22, live_aboard_where.js): the card a hold on the compass opens, opened; north saved from
// it; Home Assistant's latitude and longitude copied; its way to Home Assistant's General settings and to Settings'
// GPS Bridge followed. Each time; never a bearing, a place or a time.
export const COMPASS_WORDS = ["opened", "north_saved", "copied", "go_ha", "go_bridge"];
// The bottom bar (2026-12-24, live_aboard.js seg; the interface review found it not counted at all): each button pressed,
// one word per button, each time (house3d_bar:<word>): Walls' Cut, Up, Down, Glass and the roof; the floor stepper's ▲,
// the floor's name, ▼, All and Explode; Walk; Iso, Top, ⟳ 90° and Fit; Views ▾; the narrow bar's Walls ▾ and View ▾;
// full screen; Furnish's 3D and Plan. And How it works opened (house3d_help:<from>:<screen>), from Views ▾ (or View ▾)
// or the ⋯ list's foot, on a wall, a touch screen or with a mouse. Never a room, a floor's name or a time.
export const BAR_WORDS = ["cut", "up", "down", "glass", "roof", "floor_up", "floor", "floor_down", "all", "explode", "walk",
  "iso", "top", "turn", "fit", "views", "walls_menu", "view_menu", "full", "plan_3d", "plan"];
export const HELP_FROM = ["views", "show", "homes"];
export const HELP_SCREENS = ["wall", "touch", "mouse"];
// The names of what is tracked (2026-12-24, live_aboard_raised.js layoutNames), once per page load each: names laid out
// (two or more), one shown as a chip of dots on each other, one a tap opened, and a layout that could not keep every
// name apart. Whether real houses ever see names they cannot read; never a name, a room or how many.
export const NAME_WORDS = ["laid", "grouped", "opened", "crowded"];
// Going home by itself (2026-12-24, live_aboard_panel.js; telemetry.py HOUSE3D_REST_WORDS): a wall's bars, hidden by a
// pinch, shown again as it flew back home. Once per page load; never where.
export const REST_WORDS = ["bars_back"];
export const HOUSE3D_EVENTS = ["house3d_opened", ...HOUSE3D_FALLBACK_KINDS.map(k => `house3d_fallback:${k}`), ...GFX_OFF_WORDS.map(w => `house3d_gfx_off:${w}`), ...WALL_DRAW_KINDS.map(k => `house3d_wall_draw:${k}`), "house3d_wet_window",
  "house3d_loft_rail", "house3d_mezzanine", "house3d_wall_capped", "house3d_scan_size", "house3d_scan_fill", ...HOUSE_SIZE_BANDS.map(b => `house3d_fallback_size:${b}`),
  ...STAIR_USE_EVENTS, ...SHOW_EVENTS, ...LOOK_KINDS.map(k => `house3d_look:${k}`), ...ROOM_WAYS.map(w => `house3d_rooms:${w}`), "house3d_room_set",
  ...FIN.FINISH_EVENTS,
  ...WALK_WAYS.map(w => `house3d_walk:${w}`), ...ROBOT_EVENTS, ...COMPASS_WORDS.map(w => `house3d_compass:${w}`),
  ...BAR_WORDS.map(w => `house3d_bar:${w}`), ...HELP_FROM.flatMap(f => HELP_SCREENS.map(k => `house3d_help:${f}:${k}`)),
  ...NAME_WORDS.map(w => `house3d_names:${w}`),
  ...REST_WORDS.map(w => `house3d_rest:${w}`)];
// The graphics review's 3D counters (2026-12-22, decision D4; telemetry.py GFX_FIX_EVENTS's house3d_ words, held
// equal by tests/test_gfx_report_words.py). Counts and buckets only.
//   house3d_context_restored        the graphics given back after the browser took them, once per page load
//   house3d_retry:<from>:<result>   each try the view makes by itself (lights_map.js _laHeal, capped there) after
//                                   context_lost, slow_gpu, load, error or no_webgl, and how it went
//   house3d_frame:<ms>              the median of a run of 30 or more frames drawn back to back (one each display
//                                   frame: a flight, a walk, a drag), when the run ends
//   house3d_quality:<w>             what Auto chose, once per page load: high_fast (High at 20 ms a frame or less),
//                                   high, low, flat (too slow: the flat Atlas)
//   house3d_rebuild:<ms>            each full rebuild's longest block: the build, or the frame that first draws it
//   house3d_ambient:<kind>:<min>    how long a run of something moving by itself lasted while drawn, at its end
export const RETRY_FROM = ["context_lost", "slow_gpu", "load", "error", "no_webgl"];
export const RETRY_RESULTS = ["ok", "fail"];
export const FRAME_MS = ["lt17", "17_34", "34_67", "67up"];
export const QUALITY_WORDS = ["high_fast", "high", "low", "flat"];
export const REBUILD_MS = ["lt100", "100_250", "250_500", "500up"];
export const AMBIENT_KINDS = ["rain", "snow", "fan", "people", "pulse"];
export const AMBIENT_MIN = ["lt1", "1_10", "10_60", "60up"];
export const GFX_EVENTS = ["house3d_context_restored",
  ...RETRY_FROM.flatMap(f => RETRY_RESULTS.map(r => `house3d_retry:${f}:${r}`)),
  ...FRAME_MS.map(b => `house3d_frame:${b}`), ...QUALITY_WORDS.map(w => `house3d_quality:${w}`),
  ...REBUILD_MS.map(b => `house3d_rebuild:${b}`),
  ...AMBIENT_KINDS.flatMap(k => AMBIENT_MIN.map(b => `house3d_ambient:${k}:${b}`))];
export const frameBucket = (ms) => (ms < 17 ? "lt17" : ms < 34 ? "17_34" : ms < 67 ? "34_67" : "67up");
export const rebuildBucket = (ms) => (ms < 100 ? "lt100" : ms < 250 ? "100_250" : ms < 500 ? "250_500" : "500up");
export const ambientBucket = (ms) => { const m = ms / 60000; return m < 1 ? "lt1" : m < 10 ? "1_10" : m < 60 ? "10_60" : "60up"; };
/** house3d_quality's word for what Auto chose: `use` its profile ("high", "low"), or null for the flat Atlas;
 *  `highMs` High's measured frame. */
export const qualityWord = (use, highMs) => (!use ? "flat" : use !== "high" ? "low" : highMs <= 20 ? "high_fast" : "high");
/** A run of each kind of thing moving by itself (AMBIENT_KINDS): note(now, {kind: on}) on each frame that plays them;
 *  a kind's run starts when it goes on and is counted (count(word)) when it goes off, or at end(now). */
export function ambientRuns(count){
  const since = new Map();
  const close = (k, now) => { const t0 = since.get(k); since.delete(k); count(`house3d_ambient:${k}:${ambientBucket(now - t0)}`); };
  return {
    note(now, on){
      for (const k of AMBIENT_KINDS) {
        if (on && on[k]) { if (!since.has(k)) since.set(k, now); }
        else if (since.has(k)) close(k, now);
      }
    },
    end(now){ for (const k of [...since.keys()]) close(k, now); },
  };
}
/** Frames drawn back to back (one each display frame, `n` its number) and their gaps: a run of 30 or more is counted
 *  (count(word), house3d_frame) by its median gap when a frame that is not the next one, or end(), closes it. */
export function frameRuns(count){
  let last = -2, at = 0, gaps = [];
  const close = () => { if (gaps.length >= 30) count(`house3d_frame:${frameBucket(frameMs(gaps, 0))}`); gaps = []; };
  return {
    drawn(n, t){
      if (n === last + 1) gaps.push(t - at); else close();
      last = n; at = t;
    },
    end(){ close(); last = -2; },
  };
}
const _ALLOWED = new Set([...HOUSE3D_EVENTS, ...GFX_EVENTS]);
const _counted = new Set();
/** Count `name` once per page load, and only a name from the closed list. */
export function countHouse3dOnce(name, send){
  if (!_ALLOWED.has(name) || _counted.has(name)) return false;
  _counted.add(name);
  try { if (typeof send === "function") send(name); } catch (_) { /* the report must never be the error */ }
  return true;
}
/** Count `name` each time (something a person did: the ⋯ list's), only a name from the closed list. */
export function countHouse3d(name, send){
  if (!_ALLOWED.has(name)) return false;
  try { if (typeof send === "function") send(name); } catch (_) { /* the report must never be the error */ }
  return true;
}
export function _resetHouse3dCountsForTests(){ _counted.clear(); }
/** A floor inside a taller one's height: a mezzanine in a hall (its roof is
 *  the hall's, live_aboard_storey.js houseModel). Real heights, not Explode's. */
export function hasNestedFloor(h){
  const fl = ((h && h.floors) || []).filter(f => !f.outdoor);
  const rooms = ((h && h.rooms) || []).filter(r => !r.outdoor && Array.isArray(r.pts) && r.pts.length >= 3);
  // Only where the upper floor's rooms stand over the space on the plan: a
  // two-storey house with one double-height room elsewhere is not a mezzanine.
  const over = (P, Q) => overlapOnPlan(P, Q);
  return fl.some(B => fl.some(A => {
    if (!(B.elev0 > A.elev0 + 1e-3)) return false;
    const top = B.elev0 + B.h, upper = rooms.filter(r => r.floor === B);
    // The space under it: A's rooms that rise past B's top (A's own height, or a room's own).
    return rooms.some(R => R.floor === A && top <= A.elev0 + Math.max(A.h, num(R.h) ?? A.h) + 0.05 && upper.some(U => over(U, R)));
  }));
}
/** Two rooms share some area on the plan (not merely an edge): a corner of
 *  either, pulled a little in toward its label spot, or that spot, lies
 *  inside the other. */
function overlapOnPlan(RP, RQ){
  const probes = (R) => {
    const s = R.spot || labelSpot(R.pts), out = [[s.x, s.y]];
    for (const p of R.pts) { const dx = s.x - p[0], dy = s.y - p[1], l = Math.hypot(dx, dy) || 1, k = Math.min(0.2, l / 2) / l; out.push([p[0] + dx * k, p[1] + dy * k]); }
    return out;
  };
  return probes(RP).some(([x, y]) => inPoly(x, y, RQ.pts)) || probes(RQ).some(([x, y]) => inPoly(x, y, RP.pts));
}

// ── Tunables (metres) ────────────────────────────────────────────────────────
export const FLOOR_TO_FLOOR_M = 2.8;      // the Floor Heights table's blank (maps.js)
export const SLAB_T = 0.15;               // the slab under every room tile
const SHARE_TOL = 0.65;                   // two facing room edges this close are ONE wall (the gap is its thickness)
const SHARE_COS = Math.cos(6 * Math.PI / 180);   // ...and no more than 6° apart
const BEHIND = 2.0;                       // a lone edge with an indoor room this close behind it is an inside wall
export const EXT_T = 0.14;                // outside wall thickness
const MIN_T = 0.10;                       // the thinnest shared wall
export const CUT_H = 0.42;                // what is left of a wall that is cut away
const BAR_TOL = 0.40, BAR_COS = Math.cos(8 * Math.PI / 180);   // a barrier this close to a wall's line replaces that stretch
// An open edge needs a guard where it drops more than this (the IBC and IRC's
// 30 in: a step down, a split level, gets none).
export const GUARD_DROP_M = 0.76;
export const DOOR_H = DRAFT.DOOR_HEAD_M, SILL_H = DRAFT.WINDOW_SILL_M, HEAD_H = DRAFT.WINDOW_HEAD_M, RAIL_H = 1.0;
const WALL_EXT = "#d6cfc2", WALL_INT = "#ebe6dd", DOOR_COL = "#8b6a4f", GARAGE_DOOR_COL = "#c3c9d0";
// The walls as drawn before anything is chosen (Furnish's floors and walls start from these).
export const WALL_COLOURS = Object.freeze({ ext: WALL_EXT, int: WALL_INT });
const RAIL_COL = "#6a6157", RAIL_GLASS = "#c9d6de", WINDOW_GLASS = "#9fd2f2";
// rf_barriers_m materials that tint a solid wall (glass and open are openings; an interior stud wall and a
// traditional outside wall are the plain walls, untinted; an energy-efficient outside wall reads as stucco).
const MAT_TINT = { metal: "#9eabb6", concrete: "#aaa69d", brick: "#a8644c", stone: "#9d978b", wood: "#a37c58", tile: "#b9b4aa",
                   exterior_efficient: "#c8bfae" };

// ── Small helpers ────────────────────────────────────────────────────────────
const num = (v) => (v === null || v === undefined || v === "" || typeof v === "boolean" ? null
  : (Number.isFinite(Number(v)) ? Number(v) : null));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const unit = (v) => { const l = Math.hypot(v[0], v[1]) || 1; return [v[0] / l, v[1] / l]; };
const perp = (v) => [-v[1], v[0]];
/** A plan direction as a turn about the vertical (the 3D view's yaw). */
export const yawOf = (v) => Math.atan2(-v[1], v[0]);

export function signedArea(P){
  let s = 0;
  for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length]; s += a[0] * b[1] - b[0] * a[1]; }
  return s / 2;
}
export function inPoly(x, y, P){
  let c = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
    const a = P[i], b = P[j];
    if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c;
  }
  return c;
}
/** [distance from (x, y) to the segment a-b, where along it (0..1)]. */
export function segDist(x, y, ax, ay, bx, by){
  const dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy;
  const t = L2 ? clamp(((x - ax) * dx + (y - ay) * dy) / L2, 0, 1) : 0;
  return [Math.hypot(x - ax - dx * t, y - ay - dy * t), t];
}
/** A hand-drawn outline made usable: numbers only, no doubled points, no
 *  closing point, and counter-clockwise, so each edge's outward normal is
 *  (dy, -dx). */
export function cleanPoly(raw){
  const out = [];
  for (const p of raw || []) {
    if (!Array.isArray(p) || num(p[0]) === null || num(p[1]) === null) continue;
    const q = [Number(p[0]), Number(p[1])];
    if (!out.length || dist(out[out.length - 1], q) > 0.02) out.push(q);
  }
  while (out.length > 3 && dist(out[0], out[out.length - 1]) < 0.2) out.pop();
  if (signedArea(out) < 0) out.reverse();
  return out;
}
/** Where a room's name goes: the inside point farthest from every edge, and
 *  that distance (so a long name in a small room can be drawn smaller). */
export function labelSpot(P){
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of P) { x0 = Math.min(x0, p[0]); y0 = Math.min(y0, p[1]); x1 = Math.max(x1, p[0]); y1 = Math.max(y1, p[1]); }
  const step = Math.max(0.1, Math.min(x1 - x0, y1 - y0) / 30);
  let best = { x: (x0 + x1) / 2, y: (y0 + y1) / 2, r: 0.3 };
  for (let x = x0 + step / 2; x < x1; x += step) {
    for (let y = y0 + step / 2; y < y1; y += step) {
      if (!inPoly(x, y, P)) continue;
      let r = Infinity;
      for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length]; r = Math.min(r, segDist(x, y, a[0], a[1], b[0], b[1])[0]); }
      if (r > best.r) best = { x, y, r };
    }
  }
  return best;
}
function circlePoly(cx, cy, r, n = 24){
  const out = [];
  for (let i = 0; i < n; i++) { const a = i / n * Math.PI * 2; out.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]); }
  return out;
}

// ── Floors ───────────────────────────────────────────────────────────────────
// Stacked at their real heights: the backend's floor_elevations (an explicit
// base_elevation_m wins there, else the running sum of floor_to_floor_m, and
// floors on one storey share a base — model_store.floor_base_elevations_m).
// A floor it does not know (an older backend, a floor only the fabric names)
// stacks on the ones before it; an outdoor one sits at the lowest indoor
// floor. The fabric's "__outside__" is the registry's "outside" when there
// is one (the same rule as fabricFrame and floorIdAtLevel).
// ── Split levels (0.38.190) ──────────────────────────────────────────────────
/** Rooms whose floor sits above (or below) the rest of their floor
 *  (room_meta[name].floor_raise_m: an office up a longer flight than the
 *  bedrooms beside it, a step-down living room) drawn as a level of their
 *  own, the way Chief Architect raises one room's floor: every room of one
 *  floor raised by the same amount shares one level "<floor>~<raise>" (so
 *  two side by side share their wall), at the floor's height plus the raise;
 *  everything placed in those rooms (lights, scanners, beacons, sensors)
 *  moves onto it. Its ceiling stays level with its floor's where a higher
 *  floor stands over it (the room is that much lower), else it keeps the
 *  floor's full height; a raised level stands on stem walls down to its
 *  floor (readFloors: stem). Its doors and windows go with it
 *  (splitBarriers). Nothing stored changes; a model with no raised
 *  room comes back as it was. The level follows its floor's chip
 *  (chipElev) and never gets one of its own. */
export function splitLevels(model){
  // Already split (the view's redraw hands back the model it was given, 2026-10-29:
  // split twice, a raised room rose twice as far): as it is.
  if (model && Array.isArray(model.split_levels)) return model;
  const rm = (model && model.room_meta) || {}, geo = (model && model.room_geometry_m) || {};
  const raised = Object.entries(rm).filter(([n, m]) => m && typeof m === "object" && Math.abs(num(m.floor_raise_m) ?? 0) >= 0.05
                                                       && geo[n] && typeof geo[n] === "object");
  if (!raised.length) return model;
  const floors = Array.isArray(model.floors) ? model.floors.slice() : [];
  const elevs = { ...(model.floor_elevations || {}) };
  const out = { ...model, floors, floor_elevations: elevs, room_geometry_m: { ...geo } };
  const polyOf = (g) => g.type === "circle" ? circlePoly(num(g.cx_m) || 0, num(g.cy_m) || 0, num(g.r_m) || 0.5)
    : (Array.isArray(g.points_m) ? cleanPoly(g.points_m) : []);
  const baseOf = (fid) => { const f = floors.find(x => x && String(x.id) === fid); return num(elevs[fid]) ?? num(f && f.base_elevation_m); };
  const groups = new Map();
  for (const [name, m] of raised) {
    const g = geo[name], fid = String(g.floor_id || "main"), base = baseOf(fid), pts = polyOf(g);
    if (base === null || pts.length < 3) continue;          // a floor with no height yet: drawn level, as before
    const raise = Math.round(Math.max(-1.5, Math.min(3, num(m.floor_raise_m))) * 1000) / 1000;
    const key = `${fid}~${raise}`;
    if (!groups.has(key)) groups.set(key, { fid, id: key, raise, base, rooms: [], areas: [] });
    groups.get(key).rooms.push(name); groups.get(key).areas.push(pts);
  }
  if (!groups.size) return model;
  const subs = [];
  for (const G of groups.values()) {
    const parent = floors.find(f => f && String(f.id) === G.fid) || null;
    const ph = num(parent && parent.floor_to_floor_m) ?? FLOOR_TO_FLOOR_M;
    // A room of a higher floor over any of these: the ceiling stays where the floor's is.
    const covered = Object.entries(geo).some(([n, g]) => {
      if (!g || typeof g !== "object" || G.rooms.includes(n)) return false;
      const e = baseOf(String(g.floor_id || "main"));
      if (e === null || e <= G.base + 0.05) return false;
      const P = polyOf(g);
      return P.length >= 3 && G.areas.some(A => A.some(q => inPoly(q[0], q[1], P)) || P.some(q => inPoly(q[0], q[1], A)));
    });
    const h = covered ? Math.max(1.5, ph - G.raise) : ph;
    const sign = G.raise > 0 ? "+" : "\u2212";
    floors.push({ ...(parent || {}), id: G.id, name: `${(parent && parent.name) || G.fid} ${sign}${Math.abs(G.raise)} m`,
                  parent_id: G.fid, floor_to_floor_m: h, base_elevation_m: G.base + G.raise });
    elevs[G.id] = Math.round((G.base + G.raise) * 1000) / 1000;
    for (const n of G.rooms) out.room_geometry_m[n] = { ...geo[n], floor_id: G.id };
    subs.push({ fid: G.fid, id: G.id, raise: G.raise, areas: G.areas, rooms: G.rooms.slice() });
  }
  const inSub = (S, x, y) => S.areas.some(A => inPoly(x, y, A));
  for (const key of Object.keys(model)) {
    if (!/_positions_m$/.test(key) || !model[key] || typeof model[key] !== "object" || Array.isArray(model[key])) continue;
    out[key] = Object.fromEntries(Object.entries(model[key]).map(([k, v]) => {
      const S = v && typeof v === "object" && num(v.x_m) !== null && num(v.y_m) !== null
        ? subs.find(q => String(v.floor_id || "main") === q.fid && inSub(q, num(v.x_m), num(v.y_m))) : null;
      return [k, S ? { ...v, floor_id: S.id } : v];
    }));
  }
  if (Array.isArray(model.rf_barriers_m) && model.rf_barriers_m.length) out.rf_barriers_m = splitBarriersOnce(model.rf_barriers_m, subs, geo, polyOf, rm);
  out.split_levels = subs;
  return out;
}
// A barrier this close to a room's outline runs along it (a wall's
// thickness and a little: outlines drawn either side of one wall).
const SPLIT_BAR_NEAR = 0.3;
// Tied to a sensor that says it is a door's: a lock, or a name or sensor id
// with door(s) or gate in it (glass French or patio doors, which barrierKind
// reads as glass). The 3D house knows from the sensor's own device class.
const sensorDoor = (b) => {
  const s = String((b && b.linked_entity_id) || "");
  return !!s && (/^lock\./.test(s) || /door|gate/i.test(s) || /\b(doors?|gates?)\b/i.test(String((b && b.name) || "")));
};
/** The doors and windows (rf_barriers_m) of floors with split levels, each
 *  where its room went. A window (or a stretch of tinted wall) along a raised
 *  (or sunk) room's outline, all of it, and no indoor room's left on its floor,
 *  moves onto the room's level (a raised study's windows); a driveway, patio
 *  or deck drawn beside it is not the house. A door goes by the rooms either
 *  side of the middle of each stretch of it (as openingPlaces does for one
 *  drawn in 3D): with only a level's room beside it (outside, a driveway) it
 *  moves onto the level, whole, even one that starts just past the room's
 *  corner (a sunken garage's side door); between such a room and a room left
 *  on the floor (the door from a sunken garage into the house) it stays on the
 *  floor, and the level's own wall gets a gap there (split_of: never on its
 *  own; a doorway from the door's sill to its top, measured from the floor the
 *  door stands on, so on a raised level it runs down the wall the level stands
 *  on, and above a level raised past the door's top there is none; its leaf is
 *  in the floor's wall where the steps arrive). A door between two levels of
 *  one floor goes onto the first, with a gap in the other's wall. An Open edge
 *  (a gallery) goes by the rooms either side of it all along: it stays on its
 *  floor if any stretch of it runs along a room left there, and opens the wall
 *  of every level it passes (railed over a drop). */
function splitBarriers(barriers, subs, geo, polyOf, rm){
  const N = SPLIT_BAR_NEAR;
  const area = (P) => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const q of P) { x0 = Math.min(x0, q[0]); y0 = Math.min(y0, q[1]); x1 = Math.max(x1, q[0]); y1 = Math.max(y1, q[1]); }
    return { P, box: [x0 - N, y0 - N, x1 + N, y1 + N] };
  };
  // Each split floor's indoor rooms left on it (never an outdoor one: outdoor_space.js's rule).
  const stay = new Map();
  for (const [n, g] of Object.entries(geo)) {
    if (!g || typeof g !== "object" || SURF.outdoorKind({ name: n, stored: SURF.storedSpace({ room_meta: rm }, n) }) !== "indoor"
        || subs.some(S => S.rooms.includes(n))) continue;
    const fid = String(g.floor_id || "main"), P = polyOf(g);
    if (P.length < 3 || isOutdoorFloorId(fid) || !subs.some(S => S.fid === fid)) continue;
    if (!stay.has(fid)) stay.set(fid, []);
    stay.get(fid).push(area(P));
  }
  const levels = subs.map(S => ({ S, areas: S.areas.map(area) }));
  // Near a room: in its box first (a quick no for most of a big house), then in it or by its outline.
  const near = (A, p) => p[0] >= A.box[0] && p[0] <= A.box[2] && p[1] >= A.box[1] && p[1] <= A.box[3]
    && (inPoly(p[0], p[1], A.P)
        || A.P.some((q, i) => { const r = A.P[(i + 1) % A.P.length]; return segDist(p[0], p[1], q[0], q[1], r[0], r[1])[0] <= N; }));
  const inside = (A, p) => p[0] >= A.box[0] && p[0] <= A.box[2] && p[1] >= A.box[1] && p[1] <= A.box[3] && inPoly(p[0], p[1], A.P);
  // The points N either side of a stretch, at its middle (a door) or all along it (an Open edge).
  const sidesOf = (pts, along) => {
    const out = [];
    for (let i = 0; i + 1 < pts.length; i++) {
      const a = pts[i], c = pts[i + 1], L = Math.hypot(c[0] - a[0], c[1] - a[1]);
      if (L < 1e-6) continue;
      const nx = -(c[1] - a[1]) / L, ny = (c[0] - a[0]) / L;
      const n = along ? Math.max(1, Math.ceil(L / 0.25)) : 1;
      for (let k = 0; k < n; k++) {
        const t = (k + 0.5) / n, x = a[0] + (c[0] - a[0]) * t, y = a[1] + (c[1] - a[1]) * t;
        out.push([x + nx * N, y + ny * N], [x - nx * N, y - ny * N]);
      }
    }
    return out;
  };
  const out = [];
  for (const b of barriers) {
    const fid = b && typeof b === "object" ? String(b.floor_id || "main") : null;
    const here = fid ? levels.filter(L => L.S.fid === fid) : [];
    const pts = here.length && Array.isArray(b.points_m)
      ? b.points_m.filter(p => Array.isArray(p) && num(p[0]) !== null && num(p[1]) !== null).map(p => [Number(p[0]), Number(p[1])]) : [];
    if (!pts.length) { out.push(b); continue; }
    const kind = barrierKind(b), open = kind === "open";
    // A door, as the 3D house reads one (openingKind) without the sensor's record: named a
    // door, or tied to a lock or to a sensor that isn't a window's. Glass doors with a door
    // sensor (French or patio doors: their name or sensor says door) are doors; a window
    // with a contact sensor stays a window, and no doorway is cut beside it.
    const door = !open && (sensorDoor(b) || openingKind(b, null) === "door");
    const floorRooms = stay.get(fid) || [];
    let on, shared;
    if ((door || open) && pts.length > 1) {
      const sides = sidesOf(pts, open);
      on = here.filter(L => sides.some(p => L.areas.some(A => inside(A, p)))).map(L => L.S);
      shared = sides.some(p => floorRooms.some(A => inside(A, p)));
    } else {
      // A window by its ends and middles, all of it along the room.
      const mids = pts.length > 1 ? pts.slice(1).map((q, i) => [(q[0] + pts[i][0]) / 2, (q[1] + pts[i][1]) / 2]) : pts;
      const probe = pts.concat(mids);
      on = here.filter(L => probe.every(p => L.areas.some(A => near(A, p)))).map(L => L.S);
      shared = probe.every(p => floorRooms.some(A => near(A, p)));
    }
    if (!on.length) { out.push(b); continue; }
    const home = shared ? null : on[0];
    out.push(home ? { ...b, floor_id: home.id } : b);
    if (!door && !open) continue;                                   // a window: where it is
    for (const S of on) {
      if (S === home) continue;
      const gap = { ...b, id: `${b.id}@${S.id}`, floor_id: S.id, split_of: b.id };
      delete gap.linked_entity_id; delete gap.linked_lock_entity_id;      // a gap: no sensor, no lock
      if (!open) {
        // A door's gap runs from its sill to its top, measured from the floor the door
        // stands on: on a raised level from below the level's floor (down its stem),
        // and with its top under the level's floor, no gap above the floor at all
        // (wallElements). An Open edge's stays open, full height, railed over a drop.
        const rel = (home ? home.raise : 0) - S.raise;
        gap.split_head_m = DOOR_H + rel;
        gap.split_foot_m = Math.min(0, rel);
      }
      out.push(gap);
    }
  }
  return out;
}
// The barriers split last time, by their list (the view splits on every
// update): again only when the list or the levels changed (a barrier moved
// or added in place, a room raised or lowered).
const _barrierSplits = new WeakMap();
function splitBarriersOnce(barriers, subs, geo, polyOf, rm){
  // Each point weighed by where it is in the list, so a move that keeps a sum still counts.
  let acc = barriers.length;
  barriers.forEach((b, i) => {
    if (!b || typeof b !== "object") return;
    // Its floor, material, name and sensor as text (a material or name changed in place,
    // even to one as long, is split again: a window renamed a door).
    const s = `${b.floor_id || ""}|${b.material || ""}|${b.name || ""}|${b.linked_entity_id || ""}`;
    let hs = 0;
    for (let j = 0; j < s.length; j++) hs = (hs * 31 + s.charCodeAt(j)) | 0;
    acc += hs * (i % 89 + 1);
    (Array.isArray(b.points_m) ? b.points_m : []).forEach((p, k) => {
      if (Array.isArray(p)) acc += ((Number(p[0]) || 0) * 31 + (Number(p[1]) || 0) * 17) * ((i * 7 + k) % 101 + 1);
    });
  });
  // ...and the kinds of space stored (which rooms are outdoors).
  const spaces = Object.entries(rm || {}).filter(([, m]) => m && m.space).map(([n, m]) => `${n}=${m.space}`).join(",");
  const sig = `${acc}|${subs.map(S => `${S.id}:${S.rooms.join(",")}`).join(";")}|${spaces}`;
  const was = _barrierSplits.get(barriers);
  if (was && was.sig === sig && was.geo === geo) return was.out;
  const out = splitBarriers(barriers, subs, geo, polyOf, rm);
  _barrierSplits.set(barriers, { sig, geo, out });
  return out;
}

/** A floor id as it is stored: a split level's ("upper~0.75") is its
 *  floor's. Home Assistant's floor ids never hold a "~". */
export function wholeFloorId(id){
  return typeof id === "string" && id.includes("~") ? id.slice(0, id.indexOf("~")) : id;
}
/** An edit for the 3D file (house3d_edit) with every entry's floor its
 *  whole floor: a split level is drawn, never stored. */
export function wholeFloors(ch){
  if (!ch || typeof ch !== "object") return ch;
  const out = { ...ch };
  for (const [s, sec] of Object.entries(ch)) {
    if (!sec || typeof sec !== "object" || Array.isArray(sec)) continue;
    out[s] = Object.fromEntries(Object.entries(sec).map(([k, e]) =>
      [k, e && typeof e === "object" && typeof e.floor_id === "string" && e.floor_id.includes("~") ? { ...e, floor_id: wholeFloorId(e.floor_id) } : e]));
  }
  return out;
}
export function floorCanon(floorList){
  const ids = new Set((floorList || []).map(f => String(f && f.id)));
  return (id) => {
    const s = String(id || "main");
    return s === "__outside__" && ids.has("outside") ? "outside" : s;
  };
}
/** gap (m): Explode (live_aboard.js) lifts each indoor storey this much more
 *  than the one under it, so every floor shows with All picked (as
 *  neonplan3d's explode does). Everything drawn reads its floor's elev, so
 *  the house, its devices and its picking move together; nothing stored is
 *  absolute, so nothing saved changes. */
export function readFloors(model, floorList, gap = 0){
  const reg = Array.isArray(floorList) && floorList.length ? floorList : ((model && model.floors) || []);
  const canon = floorCanon(reg);
  const elev = (model && model.floor_elevations) || {};
  const floors = [], byId = new Map();
  const add = (raw, id) => {
    if (!id || byId.has(id)) return;
    const f = {
      id, name: String((raw && raw.name) || id),
      elev: num(elev[id]) ?? num(raw && raw.base_elevation_m),
      h: num(raw && raw.floor_to_floor_m) ?? FLOOR_TO_FLOOR_M,
      outdoor: isOutdoorFloorId(id),
    };
    if (raw && raw.parent_id) f.parent = String(raw.parent_id);
    if (!(f.h > 0.5)) f.h = FLOOR_TO_FLOOR_M;
    floors.push(f); byId.set(id, f);
  };
  for (const f of reg) if (f && f.id !== undefined && f.id !== null) add(f, String(f.id));
  // A split level's floor (splitLevels) is in the model's list, not the registry's.
  const own = (id) => ((model && model.floors) || []).find(f => f && String(f.id) === id) || { id };
  for (const g of Object.values((model && model.room_geometry_m) || {})) if (g && typeof g === "object") add(own(canon(g.floor_id)), canon(g.floor_id));
  for (const lp of Object.values((model && model.light_positions_m) || {})) if (lp && typeof lp === "object") add({ id: canon(lp.floor_id) }, canon(lp.floor_id));
  let run = 0;
  for (const f of floors) {
    if (f.outdoor) continue;
    if (f.elev === null) f.elev = run;
    run = Math.max(run, f.elev + f.h);
  }
  const indoor = floors.filter(f => !f.outdoor && f.elev !== null).map(f => f.elev);
  const ground = indoor.length ? Math.min(...indoor) : 0;
  for (const f of floors) if (f.elev === null) f.elev = ground;
  floors.sort((a, b) => a.elev - b.elev || Number(a.outdoor) - Number(b.outdoor));
  // elev0: where it really is; a stair's rise is always worked from that.
  for (const f of floors) f.elev0 = f.elev;
  // A split level shows with its floor (chipElev) and knows its room's outline.
  for (const S of (model && model.split_levels) || []) {
    const f = byId.get(S.id), P = byId.get(S.fid);
    if (f) { f.areas = S.areas; f.chipElev = P ? P.elev : f.elev; f.stem = S.raise > 0 ? S.raise : 0; }
  }
  if (gap > 0) {
    // A split level moves with its floor (its chip's height), not as a storey of its own.
    const lvl = (f) => f.chipElev ?? f.elev;
    const levels = [...new Set(floors.filter(f => !f.outdoor).map(lvl))].sort((a, b) => a - b);
    for (const f of floors) if (!f.outdoor) { const k = Math.max(0, levels.indexOf(lvl(f))) * gap; f.elev += k; if (f.chipElev !== undefined) f.chipElev += k; }
  }
  // A thing on a floor, standing in one of its split levels: that level's id.
  const canonAt = (fid, x, y) => {
    const c = canon(fid);
    if (num(x) === null || num(y) === null) return c;
    const S = floors.find(f => f.parent === c && f.areas && f.areas.some(A => inPoly(Number(x), Number(y), A)));
    return S ? S.id : c;
  };
  return { floors, byId, canon, canonAt, ground };
}

/** The highest walking surface the floor chips leave showing: null for all
 *  floors, else the top of the chosen floor(s). Floors above it are hidden,
 *  as in The Sims. */
export function topFloorElev(floors, topIds){
  if (!topIds) return null;
  const ids = topIds instanceof Set ? topIds : new Set([].concat(topIds).map(String));
  let top = null;
  for (const f of floors || []) if (ids.has(f.id)) top = top === null ? f.elev : Math.max(top, f.elev);
  return top;
}
export function floorShown(floor, topElev){
  return topElev === null || (floor.chipElev ?? floor.elev) <= topElev + 1e-3;
}

// ── Rooms ────────────────────────────────────────────────────────────────────
/** A room's own height (room_meta[name].height_m: metres from its floor to
 *  the top of its space, as a floor's floor_to_floor_m), or null: its floor's. */
export function roomHeight(model, name){
  const meta = model && model.room_meta && model.room_meta[name];
  const v = meta && meta.height_m;
  return typeof v === "number" && Number.isFinite(v) && v > 0.5 ? v : null;
}
/** Rooms on their floors. h: the room's height (its own, else its floor's).
 *  A room's own height is for a room TALLER than its floor; a lower one is
 *  read as the floor's, so it never shortens a wall or makes a lower roof. */
export function readRooms(model, F){
  const rooms = [];
  let i = 0;
  for (const [name, g] of Object.entries((model && model.room_geometry_m) || {})) {
    if (!g || typeof g !== "object") continue;
    const fl = F.byId.get(F.canon(g.floor_id));
    let raw = null;
    if (g.type === "circle") raw = circlePoly(num(g.cx_m) || 0, num(g.cy_m) || 0, num(g.r_m) || 0.5);
    else if (Array.isArray(g.points_m)) raw = g.points_m;
    const pts = raw ? cleanPoly(raw) : [];
    if (!fl || pts.length < 3) continue;
    const surface = SURF.roomSurface(model, name);           // only where one is set: every other room as before
    const stored = SURF.storedSpace(model, name);
    rooms.push({ name, floor: fl, pts, idx: i++, color: roomColor(name, model),
                 outdoor: SURF.outdoorKind({ name, ground: fl.outdoor, stored }) !== "indoor", spot: labelSpot(pts), h: Math.max(roomHeight(model, name) ?? fl.h, fl.h),
                 stored, ...(surface ? { surface } : {}) });
  }
  // What kind of space each room is: outdoor_space.js's one rule, from the
  // facts it reads of the house (houseFacts, as the Rooms page does): a name
  // alone (a gallery called "Deck A") does not take a room outdoors where it
  // stands in a lower floor's room that rises past it (within); an outdoor
  // room with a room of a higher floor over most of it is covered (over).
  // What is over it, spot by spot (covers): a covered patio's lights hang
  // from it and rain keeps off it only there; past its edge it is open.
  // Covered with nothing over it (a porch with its own roof, chosen): roofed
  // at its floor's height (coverH; the view draws that roof), its own roof
  // over all of it.
  const facts = SURF.houseFacts(model, isOutdoorFloorId);
  for (const r of rooms) {
    const f = facts[r.name] || { within: false, over: false, covers: [] };
    r.within = f.within; r.over = f.over;
    r.kind = SURF.outdoorKind({ name: r.name, ground: r.floor.outdoor, stored: r.stored, within: f.within, over: f.over });
    r.outdoor = r.kind !== "indoor";
    if (r.kind !== "covered") continue;
    r.covered = true;
    r.covers = f.covers;
    if (f.over || f.covers.length) continue;
    r.roofed = true; r.coverH = r.floor.h;
    r.covers = [{ pts: r.pts, h: r.coverH + SLAB_T }];        // its roof's underside: as a floor's slab over it
  }
  return rooms;
}
export function roomAt(rooms, x, y){
  for (const r of rooms) if (inPoly(x, y, r.pts)) return r;
  return null;
}
// A room's floor takes its colour (which room it is) toward a grey as light
// as itself: a little under furniture, most where nothing stands (most rooms
// of a house before Furnish): a bare floor of flat colour reads as a carpet
// and outshouts the light's glow and motion's drawn over it. How much the
// room's pieces cover, their footprints over its area, sets how bare it is
// (covered: this much or more is furnished).
export const FLOOR_CALM = Object.freeze({ bare: 0.7, furnished: 0.3, covered: 0.25 });
/** How bare a room is (1: nothing stands in it, 0: furnished) for how much of it furniture covers (0..1). */
export function bareness(cover){
  return 1 - clamp((num(cover) ?? 0) / FLOOR_CALM.covered, 0, 1);
}
/** How calm its floor is (0: its room's colour, 1: grey) for how much of it furniture covers (0..1). */
export function floorCalm(cover){
  return FLOOR_CALM.furnished + (FLOOR_CALM.bare - FLOOR_CALM.furnished) * bareness(cover);
}
/** How much of each room furniture covers (0..1), in the rooms' order. pieces:
 *  the 3D file's {id: piece} as drawn; a piece is in a room of floor `fid`
 *  when it stands there (at(floor_id, x, y): the floor it is drawn on, a split
 *  level's own); stairs (isStairs) are not furniture. */
export function roomCovers(rooms, fid, pieces, at, isStairs){
  const list = rooms || [], sum = list.map(() => 0);
  for (const p of Object.values(pieces || {})) {
    if (!p || (isStairs && isStairs(p))) continue;
    const x = num(p.x_m), y = num(p.y_m), r = p.recipe || {};
    if (x === null || y === null) continue;
    const f = String(p.floor_id || "main");
    if (String(at ? at(f, x, y) : f) !== String(fid)) continue;
    const i = list.indexOf(roomAt(list, x, y));
    if (i >= 0) sum[i] += clamp(num(r.width_m) ?? 0.5, 0, 8) * clamp(num(r.depth_m) ?? 0.5, 0, 8);
  }
  return list.map((rm, i) => { const a = Math.abs(signedArea(rm.pts || [])); return a > 0 ? clamp(sum[i] / a, 0, 1) : 0; });
}
/** How high the space is over (x, y) on `floor`, in metres above it: the
 *  indoor room there's own height (a tall room's ceiling), else the floor's.
 *  Without room heights this is always the floor's, so nothing moves. */
export function ceilAt(rooms, floor, x, y){
  const fh = floor ? floor.h : FLOOR_TO_FLOOR_M;
  if (num(x) === null || num(y) === null) return fh;
  for (const r of rooms || []) {
    if ((r.outdoor && !r.covered) || !(r.floor === floor || (r.floor && floor && r.floor.id === floor.id)) || !inPoly(x, y, r.pts)) continue;
    // A covered patio: the underside of what is over this spot (readRooms
    // covers); past the cover's edge it is open, as a deck.
    if (r.covered) { const c = SURF.coverAt(r.covers, x, y); if (c !== null) return c; continue; }
    return Math.max(fh, num(r.h) ?? fh);
  }
  return fh;
}

// ── Walls from the room outlines ─────────────────────────────────────────────
// Every room edge is a wall. Two rooms' edges that run along each other,
// facing, within SHARE_TOL, are ONE wall between them: built once, as thick as
// the gap, centred in it. An edge with nothing beside it is an outside wall,
// unless an indoor room (or another wall's thickness — the stub left where two
// hand-drawn rooms meet) lies just behind it, which makes it an inside wall
// along an unmapped hall. Outdoor rooms have no walls of their own, only a
// rail round a raised deck. A wall rises to its room's height (a room's own,
// set in the Rooms editor, else its floor's): wallH, only where that is not
// the floor's. A wall between a tall room and a lower one rises to the tall
// one's, unless a room upstairs stands on the lower one there (`above`):
// then that room's own walls take over at its floor. A tall room's outside
// wall does the same, stretch by stretch along its line.
function wallPiece(A, p, q, o0, o1, cls, thick, shared){
  return {
    x0: A.a[0] + A.ux * p + A.nx * o0, y0: A.a[1] + A.uy * p + A.ny * o0,
    x1: A.a[0] + A.ux * q + A.nx * o1, y1: A.a[1] + A.uy * q + A.ny * o1,
    nx: A.nx, ny: A.ny, cls, thick, shared, kind: cls === "rail" ? "rail" : "wall", mat: null, barrier: null,
  };
}
export function deriveWalls(floor, rooms, ground, above = null, facade = null){
  const edges = [];
  for (const r of rooms) {
    const P = r.pts;
    for (let i = 0; i < P.length; i++) {
      const a = P[i], b = P[(i + 1) % P.length], dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy);
      if (L >= 0.03) edges.push({ room: r, a, b, L, ux: dx / L, uy: dy / L, nx: dy / L, ny: -dx / L });
    }
  }
  const out = [];
  for (const A of edges) {
    // Every stretch of A that another room's edge runs along, facing it.
    const ivs = [];
    for (const B of edges) {
      if (B.room === A.room || A.nx * B.nx + A.ny * B.ny > -SHARE_COS) continue;
      const rel = (p) => [(p[0] - A.a[0]) * A.ux + (p[1] - A.a[1]) * A.uy, (p[0] - A.a[0]) * A.nx + (p[1] - A.a[1]) * A.ny];
      const [ta, sa] = rel(B.a), [tb, sb] = rel(B.b);
      const lo = Math.max(0, Math.min(ta, tb)), hi = Math.min(A.L, Math.max(ta, tb));
      if (hi - lo < 0.05) continue;
      const sAt = (t) => sa + (sb - sa) * (t - ta) / (tb - ta);
      const s0 = sAt(lo), s1 = sAt(hi);
      if (Math.abs(s0) > SHARE_TOL || Math.abs(s1) > SHARE_TOL) continue;
      ivs.push({ lo, hi, B: B.room, sAt, d: Math.abs(s0) + Math.abs(s1) });
    }
    const cuts = [0, A.L];
    for (const v of ivs) cuts.push(v.lo, v.hi);
    cuts.sort((p, q) => p - q);
    const segs = [];
    for (let k = 0; k + 1 < cuts.length; k++) {
      const p = cuts[k], q = cuts[k + 1];
      if (q - p < 1e-4) continue;
      const m = (p + q) / 2;
      let best = null;
      for (const v of ivs) if (v.lo <= m && m <= v.hi && (!best || v.d < best.d)) best = v;
      const last = segs[segs.length - 1];
      if (last && last.v === best) last.q = q; else segs.push({ p, q, v: best });
    }
    // A raised level's outside walls reach down to its floor (stem walls, readFloors).
    const tall = (pc, h) => { if (num(h) !== null && Math.abs(h - floor.h) > 1e-6) pc.wallH = h; if (floor.stem > 0) pc.stem = floor.stem; return pc; };
    for (const g of segs) {
      if (!g.v) {
        if (g.q - g.p < 0.12) continue;
        if (A.room.outdoor) { if (!floor.outdoor && floor.elev > ground + 0.5) out.push(wallPiece(A, g.p, g.q, 0, 0, "rail", 0.05, false)); }
        else if (!facade) out.push(tall(wallPiece(A, g.p, g.q, EXT_T / 2, EXT_T / 2, "ext", EXT_T, false), A.room.h));
        else {
          // Where a room on another floor has its outside wall on this same
          // line (a gallery along a tall room's facade), only one of the two
          // is built over the height they share: the tall room's wall stops
          // where the upper room's floor starts if that room reaches its top,
          // else the upper room's stretch is left to the tall wall that
          // already covers it. Never two walls in one plane, one band.
          const mid = (g.p + g.q) / 2;
          const inward = inPoly(A.a[0] + A.ux * mid + A.nx * 0.3, A.a[1] + A.uy * mid + A.ny * 0.3, A.room.pts) ? 0.3 : -0.3;
          const top = floor.elev0 + A.room.h;
          const heightAt = (t) => {
            const x = A.a[0] + A.ux * t, y = A.a[1] + A.uy * t;
            const xi = x + A.nx * inward, yi = y + A.ny * inward, xo = x - A.nx * inward, yo = y - A.ny * inward;
            const R = facade.lower(xi, yi, xo, yo);
            if (R && R.floor.elev0 + R.h > top + 0.05) return null;                 // covered by the tall wall below
            if (A.room.h > floor.h + 1e-6) {
              const U = facade.upper(xi, yi, xo, yo);
              if (U && U.floor.elev0 < top - 0.05 && U.floor.elev0 + U.h >= top - 0.05) return U.floor.elev0 - floor.elev0;
            }
            return A.room.h;
          };
          const n = Math.max(1, Math.ceil((g.q - g.p) / 0.25)), runs = [];
          for (let k = 0; k < n; k++) {
            const t0 = g.p + (g.q - g.p) * k / n, t1 = g.p + (g.q - g.p) * (k + 1) / n, hh = heightAt((t0 + t1) / 2);
            const last = runs[runs.length - 1];
            if (last && last.h === hh) last.q = t1; else runs.push({ p: t0, q: t1, h: hh });
          }
          runs.forEach((r, k) => {
            if (r.h === null) return;
            const pc = tall(wallPiece(A, r.p, r.q, EXT_T / 2, EXT_T / 2, "ext", EXT_T, false), r.h);
            // Where one stretch meets the next, the ends abut (no corner to close).
            if (k > 0) pc.corner0 = false;
            if (k < runs.length - 1) pc.corner1 = false;
            out.push(pc);
          });
        }
        continue;
      }
      // Shared: built once, by the lower-numbered indoor room.
      const R = A.room, B = g.v.B;
      const builder = !R.outdoor && !B.outdoor ? (R.idx < B.idx ? R : B) : !R.outdoor ? R : !B.outdoor ? B : null;
      if (builder !== R) continue;
      const s0 = g.v.sAt(g.p), s1 = g.v.sAt(g.q);
      const pc = wallPiece(A, g.p, g.q, s0 / 2, s1 / 2, B.outdoor ? "ext" : "int",
        clamp((Math.abs(s0) + Math.abs(s1)) / 2, MIN_T, SHARE_TOL), true);
      let wh = R.h;
      if (!B.outdoor && num(B.h) !== null && num(R.h) !== null && B.h !== R.h) {
        // Up past the lower room only where nothing upstairs stands on it.
        const low = B.h < R.h ? B : R, hi = Math.max(R.h, B.h), t = (g.p + g.q) / 2;
        const mx = A.a[0] + A.ux * t, my = A.a[1] + A.uy * t, k = inPoly(mx + A.nx * 0.3, my + A.ny * 0.3, low.pts) ? 0.3 : -0.3;
        wh = above && above(mx + A.nx * k, my + A.ny * k, floor.elev0 + low.h) ? low.h : hi;
      }
      out.push(tall(pc, wh));
    }
  }
  const inWall = (x, y, self) => out.some(q => q !== self && q.kind === "wall"
    && segDist(x, y, q.x0, q.y0, q.x1, q.y1)[0] < q.thick / 2 + 0.02);
  for (const pc of out) {
    if (pc.cls !== "ext" || pc.shared) continue;
    probe: for (const t of [0.2, 0.5, 0.8]) {
      for (const d of [0.25, 0.6, 1.0, 1.5, BEHIND]) {
        const x = pc.x0 + (pc.x1 - pc.x0) * t + pc.nx * d, y = pc.y0 + (pc.y1 - pc.y0) * t + pc.ny * d;
        if (rooms.some(r => !r.outdoor && inPoly(x, y, r.pts)) || inWall(x, y, pc)) { pc.cls = "int"; break probe; }
      }
    }
  }
  return out;
}

// ── Walls under a floor above ────────────────────────────────────────────────
// A wall rises to its room's height, else its floor's. Where a room of a
// higher floor starts below that top and stands over the wall — its floor on
// both sides of it, or the wall under the seam between two of its rooms —
// the wall stops under that floor, stretch by stretch (a hall floor given a
// tall height under a walkway, a tall room an upper room overhangs, a split
// level). A wall between two rooms of this floor with an upper room over one
// side only stops there too where that room reaches the wall's top or its
// edge along the wall is Open (Loft) (`openAt`: a walkway along a hall);
// a tall room's outside wall is left to deriveWalls' facade rule. Then a
// tall stretch joined to no other tall wall and shorter than STUB_M (an
// outline's tiny jog, a cut-off end) keeps its floor's height, so it is
// never a needle. pc.capped marks both (the usage report's house3d_wall_capped).
// A house whose upper floors start at the top of the ones below meets none
// of this: its walls are the pieces deriveWalls made, untouched.
const STUB_M = 0.3;                       // a tall stretch shorter than this, joined to no other, is a needle
export function settleWalls(floor, pieces, rooms, openAt = null){
  if (floor.outdoor) return pieces;
  const ups = (rooms || []).filter(r => r.floor !== floor && !r.floor.outdoor && !r.outdoor && r.floor.elev0 > floor.elev0 + 0.5);
  // [distance, dx, dy]: from (x, y) to the nearest point of r's outline.
  const near = (x, y, r) => {
    let best = [Infinity, 0, 0]; const P = r.pts;
    for (let i = 0; i < P.length; i++) {
      const a = P[i], b = P[(i + 1) % P.length], [dd, t] = segDist(x, y, a[0], a[1], b[0], b[1]);
      if (dd < best[0]) best = [dd, a[0] + (b[0] - a[0]) * t - x, a[1] + (b[1] - a[1]) * t - y];
    }
    return best;
  };
  const GAP = SHARE_TOL / 2 + 0.05;
  // Over (x, y), one of these floors' rooms, or the wall between two of them
  // (the two on opposite sides of it: not a spot outside, beside both).
  const over = (U, x, y) => U.some(r => inPoly(x, y, r.pts)) || U.some(r => {
    const a = near(x, y, r);
    return a[0] < GAP && U.some(q => { if (q === r) return false; const b = near(x, y, q); return b[0] < GAP && a[1] * b[1] + a[2] * b[2] < 0; });
  });
  const out = [];
  for (const pc of pieces) {
    const H = num(pc.wallH) ?? floor.h, top = floor.elev0 + H;
    // More than a slab's worth into the wall (floors stacked 0.1 m into each other are not).
    const U = pc.kind === "wall" ? ups.filter(r => r.floor.elev0 < top - 0.3) : [];
    if (!U.length) { out.push(pc); continue; }
    const byFloor = [...new Set(U.map(r => r.floor))].map(f => U.filter(r => r.floor === f));
    const L = Math.hypot(pc.x1 - pc.x0, pc.y1 - pc.y0), d = pc.thick / 2 + 0.05;
    const heightAt = (t) => {
      const x = pc.x0 + (pc.x1 - pc.x0) * t, y = pc.y0 + (pc.y1 - pc.y0) * t;
      let h = H;
      for (const G of byFloor) {
        const xa = x + pc.nx * d, ya = y + pc.ny * d, xb = x - pc.nx * d, yb = y - pc.ny * d, A = over(G, xa, ya), B = over(G, xb, yb);
        const one = !(A && B) && (A || B) && pc.shared && pc.cls === "int" && (G.some(r => G[0].floor.elev0 + r.h >= top - 0.05
          && (A ? inPoly(xa, ya, r.pts) : inPoly(xb, yb, r.pts))) || !!(openAt && openAt(G[0].floor, x, y, d)));
        if ((A && B) || one) h = Math.min(h, G[0].floor.elev0 - floor.elev0);
      }
      return h;
    };
    const n = Math.max(1, Math.ceil(L / 0.25)), runs = [];
    for (let k = 0; k < n; k++) {
      const t0 = k / n, t1 = (k + 1) / n, hh = heightAt((t0 + t1) / 2), last = runs[runs.length - 1];
      if (last && last.h === hh) last.q = t1; else runs.push({ p: t0, q: t1, h: hh });
    }
    if (runs.length === 1 && runs[0].h === H) { out.push(pc); continue; }
    runs.forEach((r, k) => {
      const q = { ...pc, x0: pc.x0 + (pc.x1 - pc.x0) * r.p, y0: pc.y0 + (pc.y1 - pc.y0) * r.p,
                  x1: pc.x0 + (pc.x1 - pc.x0) * r.q, y1: pc.y0 + (pc.y1 - pc.y0) * r.q };
      delete q.wallH;
      if (Math.abs(r.h - floor.h) > 1e-6) q.wallH = r.h;
      if (r.h < H) q.capped = true;
      if (k > 0) q.corner0 = false;
      if (k < runs.length - 1) q.corner1 = false;
      out.push(q);
    });
  }
  // The tall stretches, joined where one's end meets another: a group shorter
  // than STUB_M in all stands alone above the walls round it.
  const tall = out.filter(q => q.kind === "wall" && (num(q.wallH) ?? floor.h) > floor.h + 1e-6);
  const lenOf = (q) => Math.hypot(q.x1 - q.x0, q.y1 - q.y0);
  const meets = (a, b) => [[a.x0, a.y0], [a.x1, a.y1]].some(([x, y]) => segDist(x, y, b.x0, b.y0, b.x1, b.y1)[0] < (a.thick + b.thick) / 2 + 0.05);
  const seen = new Set();
  for (const pc of tall) {
    if (seen.has(pc) || lenOf(pc) >= STUB_M) continue;
    const group = [pc]; seen.add(pc);
    for (let i = 0; i < group.length; i++) for (const q of tall) if (!seen.has(q) && (meets(group[i], q) || meets(q, group[i]))) { seen.add(q); group.push(q); }
    if (group.reduce((s, q) => s + lenOf(q), 0) >= STUB_M) continue;
    for (const q of group) { delete q.wallH; q.capped = true; }
  }
  return out;
}

// ── The barriers (rf_barriers_m) spliced into the walls ──────────────────────
// Glass (clear or low-E) reads as a window, "open" as a gap, a barrier named
// door or gate as a door; any other material tints that stretch of wall. A
// barrier along no derived wall stands on its own.
export function barrierKind(b){
  const m = String((b && b.material) || "").toLowerCase(), n = String((b && b.name) || "");
  if (m === "open") return "open";
  if (isGlass(m) || /window/i.test(n)) return "window";
  if (/\b(door|gate)\b/i.test(n) || /door/i.test(String((b && b.linked_entity_id) || ""))) return "door";
  return "wall";
}
/** A wall piece as the 3D view draws it: its middle and length. A wall or
 *  rail is lengthened by half its thickness at each end that is a corner
 *  of its wall, so corners close; an end cut beside a door, window or gap
 *  stays where it was cut. */
export function drawnSpan(pc){
  const L = Math.hypot(pc.x1 - pc.x0, pc.y1 - pc.y0);
  // A railing on an open edge too (loftRail): its ends close the gap between
  // two rooms' outlines at a corner, as a wall's do.
  const ext = pc.kind === "wall" || pc.kind === "rail" || pc.loftRail ? pc.thick / 2 : 0;
  const e0 = pc.corner0 === false ? 0 : ext, e1 = pc.corner1 === false ? 0 : ext;
  const k = L > 0 ? (e1 - e0) / 2 / L : 0;              // the middle moves toward the longer end
  return { mx: (pc.x0 + pc.x1) / 2 + (pc.x1 - pc.x0) * k, my: (pc.y0 + pc.y1) / 2 + (pc.y1 - pc.y0) * k, len: L + e0 + e1 };
}
export function applyBarriers(floor, pieces, barriers, canon, kindOf = barrierKind, looksDown = null){
  for (const b of barriers || []) {
    if (!b || typeof b !== "object" || canon(b.floor_id) !== floor.id) continue;
    // A split level's gap for a door on its floor (splitBarriers): a doorway as
    // high as the door; for an Open edge, open.
    const kind = b.split_of ? (barrierKind(b) === "open" ? "open" : "doorway") : kindOf(b), mat = String(b.material || "").toLowerCase();
    const pts = (b.points_m || []).filter(p => Array.isArray(p) && num(p[0]) !== null && num(p[1]) !== null).map(p => [Number(p[0]), Number(p[1])]);
    for (let i = 0; i + 1 < pts.length; i++) {
      const a = pts[i], c = pts[i + 1], L = dist(a, c);
      if (L < 0.03) continue;
      const ux = (c[0] - a[0]) / L, uy = (c[1] - a[1]) / L;
      let hit = false;
      for (let k = 0; k < pieces.length; k++) {
        const W = pieces[k];
        if (W.kind !== "wall" || W.barrier) continue;
        const WL = Math.hypot(W.x1 - W.x0, W.y1 - W.y0);
        if (WL < 0.03) continue;
        const wx = (W.x1 - W.x0) / WL, wy = (W.y1 - W.y0) / WL;
        if (Math.abs(ux * wx + uy * wy) < BAR_COS) continue;
        const off = (p) => Math.abs((p[0] - W.x0) * -wy + (p[1] - W.y0) * wx);
        const lim = W.thick / 2 + BAR_TOL;
        if (off(a) > lim || off(c) > lim) continue;
        const ta = (a[0] - W.x0) * wx + (a[1] - W.y0) * wy, tc = (c[0] - W.x0) * wx + (c[1] - W.y0) * wy;
        const t0 = Math.max(0, Math.min(ta, tc)), t1 = Math.min(WL, Math.max(ta, tc));
        if (t1 - t0 < 0.05) continue;
        const parts = DRAFT.splitPiece(W, WL, wx, wy, t0, t1, { kind, mat, barrier: b });
        if (num(b.split_head_m) !== null) {   // a door's gap: from its sill to its top (splitBarriers)
          for (const q of parts) if (q.barrier === b) { q.head_m = b.split_head_m; if (num(b.split_foot_m) !== null) q.foot_m = b.split_foot_m; }
        }
        pieces.splice(k, 1, ...parts);
        k += parts.length - 1;
        hit = true;
      }
      if (!hit && !b.split_of) pieces.push({ x0: a[0], y0: a[1], x1: c[0], y1: c[1], nx: uy, ny: -ux, cls: "int", thick: 0.12,
                                             shared: false, kind, mat, barrier: b, free: true });
    }
  }
  // An open edge that looks down into the house gets a railing (a mezzanine
  // over a hall, a gallery, an open stairwell; 2026-10-20): an Open (Loft)
  // barrier on an outside edge of its floor (cls "ext", not shared:
  // deriveWalls found no indoor room behind it on this floor) whose far side
  // lies over an indoor room of a lower floor whose space rises past this
  // one (looksDown): a hall given its full height. A plain storey under it
  // is a floor, not a drop (an Open doorway upstairs onto a landing nobody
  // drew as a room keeps its gap; regression review). It stays an
  // opening everywhere else ("open" kind: no wall lights on it, still an
  // opening to the edit tools); only how it is drawn changes. Between two
  // rooms on one floor, or on an edge with nothing under it (the street from
  // the main floor), it stays a plain gap.
  // The barrier's own choice comes first (2026-11-02, Mapping → Signal walls,
  // Railing: rail "glass" or "none" on the Open barrier): an edge drawn from
  // then on starts with none; one from before has no rail word and keeps the
  // rule above.
  for (const pc of pieces) {
    if (pc.kind !== "open") continue;
    const chosen = pc.barrier ? pc.barrier.rail : undefined;
    if (chosen === "glass" || chosen === "none") { pc.loftRail = chosen === "glass"; continue; }
    if (!looksDown || floor.outdoor || pc.cls !== "ext" || pc.shared || pc.free) continue;
    pc.loftRail = [0.25, 0.5, 0.75].some(t => looksDown(pc.x0 + (pc.x1 - pc.x0) * t + pc.nx * 0.4,
                                                         pc.y0 + (pc.y1 - pc.y0) * t + pc.ny * 0.4));
  }
  return pieces;
}

/** The Open (Loft) barriers with no rail word, and the word for what the
 *  drop rule draws for each (2026-11-02, live_aboard.js stampEdgeRails:
 *  railings from before become choices after a Save): [{id, rail}], "glass"
 *  where every piece of the barrier is railed, "none" where none is. Its
 *  pieces include its gap copies on split levels (splitBarriers, id
 *  "<id>@<level>"), which take the same word. A barrier drawn part railed,
 *  part gap (one polyline round a corner dropping on one leg, one edge along
 *  a floor room and a raised room) or drawn nowhere is left out: one word
 *  can't reproduce it, so it keeps the rule. */
export function edgeRailsToStamp(h, barriers){
  const out = [];
  for (const b of barriers || []) {
    if (!b || typeof b !== "object" || !b.id || b.split_of || barrierKind(b) !== "open" || b.rail === "glass" || b.rail === "none") continue;
    const pcs = [];
    for (const per of h.perFloor.values()) for (const pc of per.pieces) if (pc.kind === "open" && pc.barrier && (pc.barrier.id === b.id || pc.barrier.split_of === b.id)) pcs.push(pc);
    if (!pcs.length) continue;
    const railed = pcs.filter(pc => pc.loftRail).length;
    if (railed === pcs.length) out.push({ id: String(b.id), rail: "glass" });
    else if (railed === 0) out.push({ id: String(b.id), rail: "none" });
  }
  return out;
}

/** What a wall piece is drawn as, bottom to top, in metres above its floor
 *  (from under the slab to under the slab of the floor above, or of its
 *  room's own height, pc.wallH). A window is
 *  wall, glass, wall; a door is the slab edge, the door, a lintel; an open
 *  barrier is a gap with only the slab edge under it. `cuttable`: the part
 *  the cut-away lowers. `leaf`: the part that opens (a door's leaf, a
 *  window's pane) when a sensor says so. A door's height and a window's sill
 *  and head are the defaults unless the 3D file sets them (pc.head_m,
 *  pc.sill_m: live_aboard_draft.js applyOpenings, part C). */
export function wallElements(pc, floorH, sides = null){
  const top = (num(pc.wallH) ?? floorH) - SLAB_T, lim = DRAFT.heightLimits(top);   // wallH: its room's own height (deriveWalls)
  const len = Math.hypot(pc.x1 - pc.x0, pc.y1 - pc.y0);
  const base = pc.cls === "ext" ? WALL_EXT : WALL_INT;
  const tint = (pc.kind === "wall" && MAT_TINT[pc.mat]) || base;
  const E = [];
  // Floors and walls (live_aboard_finish.js wallSides): the wall itself, above
  // its floor, takes the colour chosen for each face (pos: toward pc's
  // normal, neg: the other, out: the outside face); a door's leaf, a pane, a
  // railing and the slab's edge stay as they are. No sides: as before.
  const paint = (e) => {
    if (sides && e.z1 > 0 && (e.col === base || e.col === tint) && (sides.pos || sides.neg)) {
      e.pos = sides.pos || e.col; e.neg = sides.neg || e.col; e.out = sides.out || 0;
    }
    return e;
  };
  const solid = (z0, z1, col, thick = pc.thick) => E.push(paint({ z0, z1, col, thick, glass: false, cuttable: true }));
  // A raised level stands on a stem wall down to the floor it is raised from (splitLevels);
  // a doorway cuts its own way through it (below).
  const stem = num(pc.stem) > 0 && pc.kind !== "rail" ? num(pc.stem) : 0;
  if (stem > 0 && pc.kind !== "doorway") solid(-SLAB_T - stem, -SLAB_T, base);
  switch (pc.kind) {
    case "rail":
      E.push({ z0: RAIL_H - 0.05, z1: RAIL_H, col: RAIL_COL, thick: 0.06, glass: false, cuttable: false });
      E.push({ z0: 0, z1: RAIL_H - 0.05, col: RAIL_GLASS, thick: 0.02, glass: true, cuttable: false });
      break;
    case "door": {
      const dh = Math.min(num(pc.head_m) ?? DOOR_H, lim.head);
      solid(-SLAB_T, 0, base);
      solid(0, dh, len > 1.8 ? GARAGE_DOOR_COL : DOOR_COL, Math.min(pc.thick, 0.07));
      E[E.length - 1].leaf = true;
      solid(dh, top, base);
      break;
    }
    case "window": {
      const sill = clamp(num(pc.sill_m) ?? SILL_H, 0, lim.sill);
      const head = Math.max(sill + 0.05, Math.min(num(pc.head_m) ?? HEAD_H, lim.head));
      solid(-SLAB_T, sill, base);
      E.push({ z0: sill, z1: head, col: WINDOW_GLASS, thick: 0.03, glass: true, cuttable: true, leaf: true });
      solid(head, top, base);
      break;
    }
    case "open":
      solid(-SLAB_T, 0, base);
      if (pc.loftRail) {   // applyBarriers: an open edge over a drop
        E.push({ z0: RAIL_H - 0.05, z1: RAIL_H, col: RAIL_COL, thick: 0.06, glass: false, cuttable: false });
        E.push({ z0: 0, z1: RAIL_H - 0.05, col: RAIL_GLASS, thick: 0.02, glass: true, cuttable: false });
      }
      break;
    case "doorway": {
      // An opening with no door in it (an archway, an open plan): the slab
      // edge, the gap, the wall over it. A split level's gap for a door on a
      // lower floor (splitBarriers, openingPlaces) runs from that door's sill
      // (foot_m, below this floor: down a raised level's stem) to its top
      // (head_m, which may be under this floor: then no gap above it at all).
      // One as high as the room or higher (an opening from the robot's map, DRAFT.robotOpeningEntry) has no wall over it.
      const low = -SLAB_T - stem;
      const foot = Math.max(low, Math.min(num(pc.foot_m) ?? 0, 0));
      const head = (num(pc.head_m) ?? 0) >= top ? top : Math.max(low, Math.min(num(pc.head_m) ?? DOOR_H, lim.head));
      if (head <= foot + 1e-6) { solid(low, top, base); break; }
      if (foot > low + 1e-6) solid(low, foot, base);
      if (head < top - 1e-6) solid(head, top, base);
      break;
    }
    default: solid(-SLAB_T, top, tint);
  }
  return E;
}

// ── The whole-house cut-away ─────────────────────────────────────────────────
// Walls: Cut (the default), Up, Down or Glass. Cut drops the walls between you
// and the rooms: an outside wall when its outside faces you, an inside wall
// unless you see it nearly edge-on. Glass picks the same walls, and the view
// draws what Cut drops as tinted glass instead (live_aboard.js placePiece);
// with a room open (rooms: true), every inside wall of that room's floor is
// glass too. Looking straight down nothing is cut (the plan is already open).
// Deck rails never drop. (camX, camY) is the camera's plan position; a cut
// wall keeps CUT_H of itself.
export const WALL_MODES = ["cut", "up", "down", "glass"];
export function wallCut(pc, camX, camY, mode, topDown, rooms = false){
  if (pc.kind === "rail") return false;
  if (mode === "down") return true;
  if ((mode !== "cut" && mode !== "glass") || topDown) return false;
  if (mode === "glass" && rooms && pc.cls !== "ext") return true;
  const mx = (pc.x0 + pc.x1) / 2, my = (pc.y0 + pc.y1) / 2;
  const vx = camX - mx, vy = camY - my, vl = Math.hypot(vx, vy);
  if (vl <= 0.3) return false;
  const d = (pc.nx * vx + pc.ny * vy) / vl;
  return pc.cls === "ext" ? d > 0.15 : Math.abs(d) > 0.25;
}

// ── Quality ──────────────────────────────────────────────────────────────────
// The plan's two profiles. Auto starts High and steps down to Low when a short
// frame-time check (the median frame interval while drawing the house) misses
// HIGH_MS; any profile slower than SLOW_MS is a slow GPU, and the flat Atlas
// shows instead. A chosen Low or High is measured too, never stepped.
export const QUALITY_PROFILES = {
  low:  { dpr: "one", shadows: false, lamps: 4, pbr: false, ao: false },
  high: { dpr: "device", shadows: true, lamps: 8, pbr: true, ao: true },
};
export const HIGH_MS = 34;                // about 30 frames a second
export const SLOW_MS = 67;                // under about 15: not usable to turn the house
export function qualitySetting(v){
  const s = String(v || "").trim().toLowerCase();
  return s === "low" || s === "high" ? s : "auto";
}
/** One step of the pick: {measure: profile} to time a profile next, {use:
 *  profile} when settled, or {fallback: "no_webgl" | "slow_gpu"}. `ms` holds
 *  what has been measured so far ({high, low}, median ms per frame). */
export function qualityStep(setting, webgl, ms){
  if (!webgl) return { fallback: "no_webgl" };
  const m = ms || {};
  const ok = (v) => Number.isFinite(v) && v <= SLOW_MS;
  const s = qualitySetting(setting);
  if (s !== "auto") {
    if (m[s] === undefined) return { measure: s };
    return ok(m[s]) ? { use: s } : { fallback: "slow_gpu" };
  }
  if (m.high === undefined) return { measure: "high" };
  if (Number.isFinite(m.high) && m.high <= HIGH_MS) return { use: "high" };
  if (m.low === undefined) return { measure: "low" };
  return ok(m.low) ? { use: "low" } : { fallback: "slow_gpu" };
}
/** A wall (High or Auto) that timed High at every pixel and can't turn the
 *  house smoothly: what to time next, before the normal steps. Quick enough to
 *  draw it when something changes: "moves", less while the camera moves and
 *  sharp when still (live_aboard.js ratioFor). Slower than that: "budget",
 *  fewer pixels all the time. null: nothing more to try (Low asked for stays Low). */
export const WALL_STILL_MS = 110;         // about 10 frames a second
export function wallNextTry(setting, ms){
  const v = ms ? ms.high : undefined;
  if (qualitySetting(setting) === "low" || v === undefined || v <= HIGH_MS) return null;
  return v <= WALL_STILL_MS ? "moves" : "budget";
}
/** The median of frame intervals, the first few (shaders compiling) dropped. */
export function frameMs(intervals, skip = 3){
  const s = (intervals || []).slice(skip).filter(Number.isFinite).sort((a, b) => a - b);
  if (!s.length) return Infinity;
  return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
}

/**
 * Fill a band of the screen with a shape, as the perspective really draws it.
 * pts: [right, up, toward the camera] about the view's middle; tanH, tanV: the
 * lens's half-width and half-height at distance 1; top, bottom, side: the
 * band's edges (-1 to 1 of the screen; top > 0 > bottom); right: the band's right edge (side unless given).
 * boxes: [{u0, u1, v0, v1}] of the screen (-1 to 1, u right, v up) no point may fall in: the regrouped Atlas's
 * controls over the view (live_aboard.js homesBoxes), each kept clear of exactly, so the shape passes beside it and
 * the rest of the band stays its. A box reaches the side of the screen it touches (the edge column the right, the foot
 * row the left); one that touches neither is kept clear of as if it reached the side it is nearer. Returns {x, y, r}:
 * how far to move the camera's middle along right and up, and how far back to
 * stand: the nearest r at which a middle exists that keeps every point inside,
 * and the middle of those that do (with boxes: the one nearest the band's middle height, centred across what is free
 * at that height).
 */
export function fillBand(pts, tanH, tanV, top, bottom, side, right = side, boxes = []){
  const spans = (r) => {
    let x0 = -Infinity, x1 = Infinity, y0 = -Infinity, y1 = Infinity;
    for (const p of pts) {
      const d = r - p[2];
      x0 = Math.max(x0, p[0] - right * tanH * d); x1 = Math.min(x1, p[0] + side * tanH * d);
      y0 = Math.max(y0, p[1] - top * tanV * d); y1 = Math.min(y1, p[1] - bottom * tanV * d);
    }
    return { x0, x1, y0, y1 };
  };
  // Each box reaches a side: from the left (a point at its height must stay right of it: the middle no further right
  // than a bound) or from the right (no further left than one); both: nothing at its height.
  const cut = boxes.map(b => {
    let left = b.u0 <= -side, rgt = b.u1 >= right;
    if (!left && !rgt) { if (b.u0 + side < right - b.u1) left = true; else rgt = true; }
    return { ...b, left, rgt };
  });
  /** A middle at distance r that keeps every point in the band and out of every box, or null. */
  const middle = (r) => {
    const s = spans(r);
    if (!(s.x0 <= s.x1 && s.y0 <= s.y1)) return null;
    const y = (s.y0 + s.y1) / 2;
    if (!cut.length) return { x: (s.x0 + s.x1) / 2, y };
    // For each point and box: the middle's heights at which the point is at the box's height ([a, b]), and there the
    // bound on the middle across (lo: at least, hi: at most). Bounds that never bind are left out.
    const runs = [];
    for (const p of pts) {
      const d = r - p[2];
      for (const n of cut) {
        const a = p[1] - n.v1 * tanV * d, b = p[1] - n.v0 * tanV * d;
        if (b < s.y0 || a > s.y1) continue;
        const lo = n.rgt ? (n.left ? Infinity : p[0] - n.u0 * tanH * d) : -Infinity;
        const hi = n.left && !n.rgt ? p[0] - n.u1 * tanH * d : Infinity;
        if (lo > s.x0 || hi < s.x1) runs.push([a, b, lo, hi]);
      }
    }
    if (!runs.length) return { x: (s.x0 + s.x1) / 2, y };
    // The heights where what binds changes; between two of them it is the same throughout. The bounds over each
    // stretch, by a segment tree over the stretches (a bound covers the stretches inside its heights).
    const ys = [s.y0, s.y1];
    for (const q of runs) { if (q[0] > s.y0 && q[0] < s.y1) ys.push(q[0]); if (q[1] > s.y0 && q[1] < s.y1) ys.push(q[1]); }
    const H = Float64Array.from(ys).sort(), K = Math.max(1, H.length - 1);
    let size = 1;
    while (size < K) size *= 2;
    const loT = new Float64Array(2 * size).fill(-Infinity), hiT = new Float64Array(2 * size).fill(Infinity);
    // The first height at or above v; the first above it.
    const from = (v) => { let i = 0, j = H.length; while (i < j) { const m = (i + j) >> 1; if (H[m] < v) i = m + 1; else j = m; } return i; };
    const past = (v) => { let i = 0, j = H.length; while (i < j) { const m = (i + j) >> 1; if (H[m] <= v) i = m + 1; else j = m; } return i; };
    for (const [a, b, lo, hi] of runs) {
      // The stretches [H[k], H[k+1]] inside [a, b] (a point at a box's very edge is not under it).
      let l = from(Math.max(a, s.y0)) + size, u = Math.min(K, past(Math.min(b, s.y1)) - 1) + size;
      for (; l < u; l >>= 1, u >>= 1) {
        if (l & 1) { loT[l] = Math.max(loT[l], lo); hiT[l] = Math.min(hiT[l], hi); l++; }
        if (u & 1) { u--; loT[u] = Math.max(loT[u], lo); hiT[u] = Math.min(hiT[u], hi); }
      }
    }
    let best = null;
    for (let k = 0; k < K; k++) {
      let lo = s.x0, hi = s.x1;
      for (let i = k + size; i >= 1; i >>= 1) { lo = Math.max(lo, loT[i]); hi = Math.min(hi, hiT[i]); }
      if (lo > hi) continue;
      const h0 = H[k], h1 = H.length > 1 ? H[k + 1] : H[k], yy = Math.min(h1, Math.max(h0, y)), off = Math.abs(yy - y);
      if (!best || off < best.off) best = { x: (lo + hi) / 2, y: yy, off };
    }
    return best;
  };
  let lo = Math.max(0.5, Math.max(...pts.map(p => p[2])) + 0.5), hi = lo;    // the camera stays in front of it
  for (let i = 0; i < 40 && !middle(hi); i++) { lo = hi; hi *= 2; }        // bounded: bad numbers must never hang a wall
  for (let i = 0; i < 40; i++) {
    const m = (lo + hi) / 2;
    if (middle(m)) hi = m; else lo = m;
  }
  const g = middle(hi);
  if (g) return { x: g.x, y: g.y, r: hi };
  const s = spans(hi);
  return { x: (s.x0 + s.x1) / 2, y: (s.y0 + s.y1) / 2, r: hi };
}

/**
 * Which controls' boxes a steady frame keeps clear of (the regrouped Atlas, live_aboard.js frameFor): every one, unless
 * it covers nothing a tap reaches at the frame that does not keep clear of it (then it may lie over that empty corner,
 * as the rail layout's bar lies over the view's foot). One by one, in order: ids, the boxes' names; fit(ids) the frame
 * keeping clear of those; covers(frame, id) whether anything tappable lies under that box at that frame. Decided from
 * the geometry alone, so the frame never changes when a control fades or comes back.
 */
export function steadyBoxes(ids, fit, covers){
  let keep = ids.slice();
  for (const id of ids) {
    const rest = keep.filter(x => x !== id);
    if (!covers(fit(rest), id)) keep = rest;
  }
  return keep;
}

// ── Lights: what each one is ─────────────────────────────────────────────────
// The Atlas's shapes (its override, else what the name says) name a family;
// Live Aboard draws a light as the real thing (docs: section 4 of the
// viewing review). Light first: what shows is where the light lands, a pool
// on the floor and a wash on the wall; the fixture is a small detail. A light
// PadSpan is not sure of is only its pool and a small plain point ("glow"),
// never an invented fixture. Sensors, readouts and locks are not lights; fans
// are drawn (a ceiling has fans on it).
export const KIND_OF_SHAPE = {
  hex: "fixture", circle: "pot", bar: "strip", line: "track", square: "tube", fan: "fan",
  pendant: "pendant", sconce: "sconce", chandelier: "chandelier", triangle: "spot", diamond: "led",
  perimeter: "perimeter",
};
// What a person can say a light is, in Live Aboard's Heights tool (stored as
// lights[<entity id>].kind in the 3D file; the map is never written).
export const LIGHT_KINDS = [
  ["glow", "Just its light"], ["fixture", "Ceiling light"], ["pot", "Pot lights"],
  ["pot_ring", "Pot lights round the room"], ["pendant", "Pendant"], ["chandelier", "Chandelier"],
  ["fan", "Ceiling fan"], ["track", "Track lights"], ["tube", "Tube or shop light"], ["spot", "Spotlight"],
  ["sconce", "Wall light"], ["vanity", "Vanity light"], ["strip", "LED strip on a wall"], ["valance", "Valance"],
  ["cove", "Cove round the room"], ["undercab", "Under the cabinets"], ["kick", "Toe-kick or stairs"],
  ["tv", "Behind the TV"], ["string", "String lights (bulbs on a wire)"], ["lamp", "Lamp"], ["panel", "Panel or display"], ["accent", "Small accent light"],
  ["led", "Status light"],
];
// The same list in the panel's language (LIGHT_KINDS stays the English one).
const KIND_WORDS = {
  glow: () => t("Just its light"), fixture: () => t("Ceiling light"), pot: () => t("Pot lights"), pot_ring: () => t("Pot lights round the room"),
  pendant: () => t("Pendant"), chandelier: () => t("Chandelier"), fan: () => t("Ceiling fan"), track: () => t("Track lights"),
  tube: () => t("Tube or shop light"), spot: () => t("Spotlight"), sconce: () => t("Wall light"), vanity: () => t("Vanity light"),
  strip: () => t("LED strip on a wall"), valance: () => t("Valance"), cove: () => t("Cove round the room"), undercab: () => t("Under the cabinets"),
  kick: () => t("Toe-kick or stairs"), tv: () => t("Behind the TV"), string: () => t("String lights (bulbs on a wire)"), lamp: () => t("Lamp"),
  panel: () => t("Panel or display"), accent: () => t("Small accent light"), led: () => t("Status light"),
};
export const lightKinds = () => LIGHT_KINDS.map(([k, label]) => [k, KIND_WORDS[k] ? KIND_WORDS[k]() : label]);
const KINDS = new Set(LIGHT_KINDS.map(([k]) => k));
// Where each kind hangs when nothing says otherwise: metres below the ceiling
// ("ceiling") or above the floor ("floor"). A per-light height is the store's
// job (P5), never the map's.
export const MOUNT = {
  pot:        { ceiling: 0.012 },
  pot_ring:   { ceiling: 0.012 },
  fixture:    { ceiling: 0 },
  glow:       { ceiling: 0.25 },
  spot:       { ceiling: 0.02 },
  tube:       { ceiling: 0.03 },
  cove:       { ceiling: 0.012 },
  track:      { ceiling: 0.08 },
  strip:      { ceiling: 0.12 },
  perimeter:  { ceiling: 0.12 },
  fan:        { ceiling: 0.36 },
  chandelier: { ceiling: 0.55 },
  pendant:    { ceiling: 0.6 },
  string:     { floor: 2.3 },
  valance:    { floor: 2.1 },
  vanity:     { floor: 2.0 },
  sconce:     { floor: 1.7 },
  panel:      { floor: 1.5 },
  undercab:   { floor: 1.4 },
  led:        { floor: 1.35 },
  tv:         { floor: 1.2 },
  accent:     { floor: 0.9 },
  lamp:       { floor: 0.75 },
  kick:       { floor: 0.1 },
};
/** The default mount height of a kind, above its floor, under a ceiling at
 *  `ceil` metres. */
export function mountHeight(kind, ceil){
  const m = MOUNT[kind] || MOUNT.fixture;
  return m.floor !== undefined ? Math.min(m.floor, ceil - 0.2) : ceil - m.ceiling;
}
// The words a name gives away (whole words of the entity id and the name).
const words = (...w) => new RegExp(`\\b(${w.join("|")})\\b`);
const POTS = words("pots?", "pot ?lights?", "potlights?", "downlights?", "down lights?", "recessed", "can lights?", "cans");
const NAME_KIND = [
  ["fan", words("fans?")], ["chandelier", words("chandeliers?")], ["pendant", words("pendants?", "hanging", "drop lights?")],
  ["vanity", words("vanity")], ["sconce", words("sconces?", "wall lights?", "wall lamps?")],
  // Before pots: "spot" holds "pot".
  ["spot", words("spots?", "spotlights?", "spot lights?", "floods?", "floodlights?", "flood lights?", "wall wash", "washers?")],
  ["tv", words("tv", "bias")],
  ["led", words("status led", "indicator", "backlight")],
  ["pot", POTS],
  ["track", words("track")],
  ["strip", words("valances?", "strips?", "coves?", "tape", "rope", "under ?cab\\w*", "ws2812\\w*", "sk6812\\w*", "neopixels?",
    "xmas", "christmas")],
  ["tube", words("flouresents?", "fluorescents?", "tubes?", "shop lights?")],
  ["fixture", words("ceiling lights?", "flush ?mounts?", "fixtures?", "dome lights?")],
];
// A strip's place, by name: a valance over a window, under the cabinets (a
// band on the counter), near the floor, behind a TV.
const STRIP_KIND = [
  ["valance", words("valances?", "windows?")], ["undercab", words("under ?cab\\w*", "counters?")],
  ["kick", words("kick\\w*", "plinths?", "stairs?", "steps?")], ["tv", words("tv", "bias", "backlights?")],
];
const STRIPS = new Set(["strip", "valance", "undercab", "kick", "tv"]);
// A WLED light that is not a strip, by the start of a word in its name.
const WLED_KIND = [["lamp", /\blamp/], ["panel", /\b(matrix|display|panel)/], ["accent", /\b(ring|pill|orb)/]];
/** What PadSpan draws a light as, in this order: (1) the kind set in Live
 *  Aboard (storedKind, the caller's); (2) the Atlas shape the person set
 *  (`override`, settings.light_shapes); (3) words in its name; (4) a
 *  footprint under 0.4 m is never a strip, whatever its name; (5) a WLED
 *  light named a lamp, matrix, display, panel, ring, pill or orb; (6) only
 *  then a WLED light is a strip. "perimeter" is a family the room settles
 *  (drawnKind). Nothing sure: "glow". */
export function guessKind(l, fp, override){
  const text = ` ${(l && l.entity_id) || ""} ${(l && l.friendly_name) || ""} `.toLowerCase().replace(/[^a-z0-9]+/g, " ");
  const named = (rules) => { const r = rules.find(([, re]) => re.test(text)); return r ? r[0] : null; };
  const strip = () => named(STRIP_KIND) || "strip";
  if (l && deviceClassOf(l).key === "fan") return "fan";
  const o = override && override !== "auto" ? KIND_OF_SHAPE[override] : null;
  if (o) return o === "strip" ? strip() : o === "perimeter" && POTS.test(text) ? "pot_ring" : o;
  const long = !!fp && fp.la >= 0.4, byName = named(NAME_KIND), k = byName === "strip" ? strip() : byName;
  if (k && (long || !STRIPS.has(k))) return k;
  if (l && (isWledLight(l) || isPartitionLight(l))) {
    const w = named(WLED_KIND);
    if (w) return w;
    if (long) return strip();
  }
  return "glow";
}
/** The kind the 3D file sets for a light ({kind}), if it is one this
 *  version draws. */
export function storedKind(stored){
  const k = stored && typeof stored === "object" ? stored.kind : null;
  return typeof k === "string" && KINDS.has(k) ? k : null;
}
// width_cm / height_cm / rotation are drawn in the Atlas's isometric screen
// frame (x' = (x - y)·cos 30°, y' = (x + y)·sin 30°), so the footprint's two
// axes are mapped back into plan metres. Markers under 30 cm carry no size.
const C30 = Math.cos(Math.PI / 6);
const isoToPlan = (sx, sy) => [sx / (2 * C30) + sy, -sx / (2 * C30) + sy];
export function footprint(lp){
  const w = (num(lp && lp.width_cm) || 0) / 100, h = (num(lp && lp.height_cm) || 0) / 100;
  if (Math.max(w, h) < 0.3) return null;
  const t = (num(lp.rotation) || 0) * Math.PI / 180;
  const e1 = isoToPlan(Math.cos(t), Math.sin(t)), e2 = isoToPlan(-Math.sin(t), Math.cos(t));
  const p1 = [e1[0] * w / 2, e1[1] * w / 2], p2 = [e2[0] * h / 2, e2[1] * h / 2];
  const l1 = 2 * Math.hypot(p1[0], p1[1]), l2 = 2 * Math.hypot(p2[0], p2[1]);
  return l1 >= l2 ? { a: p1, b: p2, la: l1, lb: l2 } : { a: p2, b: p1, la: l2, lb: l1 };
}
/** Is this Atlas device drawn as a light fixture in 3D? (lights_map.js's,
 *  so the flat map's hover box reads a height where this view does.) */
export { isFixture };
/** The lights to draw: placed (light_positions_m), known to the card, not
 *  hidden, and a fixture. Each carries the Atlas device record `l` it is
 *  painted from on every poll, and its kind as guessed (guessKind; the
 *  Atlas shapes the person set: `overrides`, settings.light_shapes). */
export function readLights(model, F, lightsByEid, hidden, overrides){
  const out = [];
  const pos = (model && model.light_positions_m) || {};
  for (const eid of Object.keys(pos).sort()) {
    const lp = pos[eid], l = lightsByEid && lightsByEid[eid];
    if (!lp || typeof lp !== "object" || !isFixture(l)) continue;
    if (hidden && typeof hidden.has === "function" && hidden.has(eid)) continue;
    const fl = F.byId.get(F.canon(lp.floor_id)), x = num(lp.x_m), y = num(lp.y_m);
    if (!fl || x === null || y === null) continue;
    const fp = footprint(lp);
    out.push({ eid, l, floor: fl, x, y, kind: guessKind(l, fp, overrides && overrides[eid]), fp,
               rot: num(lp.rotation) || 0, marginM: num(lp.margin_cm) === null ? null : Math.max(0, num(lp.margin_cm) / 100) });
  }
  return out;
}

// What a light is throwing right now, from the Atlas's device record (its
// effective state, rgb, brightness and colour temperature): on, its colour as
// sRGB 0..1, and a 0.3..1 strength from brightness. Unavailable reads as off,
// dimmer — a bulb switching changes these, never what is drawn.
export function kelvinRGB(k){
  const t = clamp(Number(k) || 2900, 1000, 40000) / 100;
  let r, g, b;
  if (t <= 66) { r = 255; g = 99.4708 * Math.log(t) - 161.1196; b = t <= 19 ? 0 : 138.5177 * Math.log(t - 10) - 305.0448; }
  else { r = 329.6987 * Math.pow(t - 60, -0.1332); g = 288.1222 * Math.pow(t - 60, -0.0755); b = 255; }
  return [clamp(r, 0, 255), clamp(g, 0, 255), clamp(b, 0, 255)];
}
export function lightLook(l){
  const st = String((l && l.state) || "unknown");
  const rgb = Array.isArray(l && l.rgb) && l.rgb.length >= 3 && l.rgb.slice(0, 3).every(v => Number.isFinite(Number(v)))
    ? l.rgb.slice(0, 3).map(Number) : kelvinRGB(l && l.ct);
  const bri = num(l && l.bri);
  return { on: st === "on", unavailable: st === "unavailable" || st === "unknown",
           rgb: rgb.map(v => clamp(v, 0, 255) / 255), f: 0.3 + 0.7 * clamp(bri === null ? 255 : bri, 0, 255) / 255 };
}
export const lookKey = (k) => `${k.on ? 1 : 0}${k.unavailable ? 1 : 0}|${k.rgb.map(v => v.toFixed(3)).join(",")}|${k.f.toFixed(3)}`;

/** The wall piece nearest (x, y) within maxD: where a wall light hangs.
 *  align: a long light only hangs on a wall running its way. */
const ALIGN_COS = Math.cos(25 * Math.PI / 180);
export function nearestWall(pieces, x, y, maxD, rails = false, align = null){
  let best = null;
  for (const pc of pieces) {
    if ((pc.kind === "rail" && !rails) || pc.kind === "open") continue;
    if (align) { const d = unit([pc.x1 - pc.x0, pc.y1 - pc.y0]); if (Math.abs(d[0] * align[0] + d[1] * align[1]) < ALIGN_COS) continue; }
    const [d, t] = segDist(x, y, pc.x0, pc.y0, pc.x1, pc.y1);
    if (d < maxD && (!best || d < best.d)) best = { d, t, pc };
  }
  if (!best) return null;
  const pc = best.pc, px = pc.x0 + (pc.x1 - pc.x0) * best.t, py = pc.y0 + (pc.y1 - pc.y0) * best.t;
  let n = [x - px, y - py];
  n = Math.hypot(n[0], n[1]) < 1e-3 ? [pc.nx, pc.ny] : unit(n);
  const off = pc.thick / 2 + 0.012;
  return { x: px + n[0] * off, y: py + n[1] * off, n, dir: unit([pc.x1 - pc.x0, pc.y1 - pc.y0]), rail: pc.kind === "rail", pc };
}
/** A light `len` long centred at (x, y) along the deck rail it is on
 *  (nearestWall's w): the part of it on the rail as drawn (drawnSpan, its
 *  corners included), so it ends where the rail does. */
export function onRail(w, x, y, len){
  const S = drawnSpan(w.pc), d = w.dir, s = (x - S.mx) * d[0] + (y - S.my) * d[1];
  const lo = Math.max(-S.len / 2, s - len / 2), hi = Math.min(S.len / 2, s + len / 2);
  if (hi - lo < 0.05) return { x, y, len: Math.min(len, 0.05) };
  const m = (lo + hi) / 2 - s;
  return { x: x + d[0] * m, y: y + d[1] * m, len: hi - lo };
}
/** The wall of `room` a light inside it runs along, at any distance (or within
 *  maxD): the nearest running `align`'s way, else the nearest. Where on it:
 *  square across from (x, y), on the room's side (as nearestWall gives it). */
export const WALL_NEAR = 0.75;             // a wall light further than this from every wall stays where it was placed, m
export function roomWall(pieces, room, x, y, align = null, maxD = Infinity){
  const find = (al) => {
    let best = null;
    for (const pc of pieces) {
      if (pc.kind === "rail" || pc.kind === "open") continue;
      const dir = unit([pc.x1 - pc.x0, pc.y1 - pc.y0]);
      if (al && Math.abs(dir[0] * al[0] + dir[1] * al[1]) < ALIGN_COS) continue;
      const [d, t] = segDist(x, y, pc.x0, pc.y0, pc.x1, pc.y1);
      if (d >= maxD || (best && d >= best.d)) continue;
      // Its face toward the room: the side (x, y) is on, a few cm in.
      const px = pc.x0 + (pc.x1 - pc.x0) * t, py = pc.y0 + (pc.y1 - pc.y0) * t, off = pc.thick / 2 + 0.012;
      let n = Math.hypot(x - px, y - py) < 1e-3 ? [pc.nx, pc.ny] : unit([x - px, y - py]);
      if (!inPoly(px + n[0] * (off + 0.05), py + n[1] * (off + 0.05), room.pts)) {
        n = [-n[0], -n[1]];
        if (!inPoly(px + n[0] * (off + 0.05), py + n[1] * (off + 0.05), room.pts)) continue;
      }
      // Square across from (x, y) on the wall's line, even past this piece.
      const s = (x - pc.x0) * dir[0] + (y - pc.y0) * dir[1], lx = pc.x0 + dir[0] * s, ly = pc.y0 + dir[1] * s;
      best = { d, pc, dir, n, x: lx + n[0] * off, y: ly + n[1] * off };
    }
    return best;
  };
  // Within maxD, a light with a run of its own takes only a wall running its way: the nearest other one would turn it.
  const w = (align && find(align)) || (align && maxD !== Infinity ? null : find(null));
  return w ? { x: w.x, y: w.y, n: w.n, dir: w.dir, rail: false, pc: w.pc } : null;
}
function grid(fp, spacing, maxN){
  if (!fp) return [[0, 0]];
  const n1 = clamp(Math.round(fp.la / spacing), 1, maxN), n2 = clamp(Math.round(fp.lb / spacing), 1, maxN), out = [];
  for (let i = 0; i < n1; i++) {
    for (let j = 0; j < n2; j++) {
      const s = (i + 0.5) / n1 * 2 - 1, t = (j + 0.5) / n2 * 2 - 1;
      out.push([fp.a[0] * s + fp.b[0] * t, fp.a[1] * s + fp.b[1] * t]);
    }
  }
  return out;
}
function growPara(fp, g){
  const ua = unit(fp.a), ub = fp.lb > 0.02 ? unit(fp.b) : perp(ua);
  return { a: [fp.a[0] + ua[0] * g, fp.a[1] + ua[1] * g], b: [fp.b[0] + ub[0] * g, fp.b[1] + ub[1] * g] };
}
const ring = (r) => ({ a: [r, 0], b: [0, r] });
// A switched-off fixture is shaded like the rest of the room: a white trim,
// a dark strip, a dark screen or body.
const OFF = { white: "#a3a9af", strip: "#646b72", screen: "#262b31", body: "#3a4047", diffuser: "#d9dcdf" };
// Pots round a room: one per corner of the loop, then evenly along each side
// about `every` metres apart, none closer than half a metre to another.
function ringSpots(loop, every){
  const P = loop.filter((p, i) => {                        // only real corners
    const a = loop[(i + loop.length - 1) % loop.length], b = loop[(i + 1) % loop.length];
    const u = unit([p[0] - a[0], p[1] - a[1]]), v = unit([b[0] - p[0], b[1] - p[1]]);
    return Math.abs(u[0] * v[1] - u[1] * v[0]) > 0.34 || u[0] * v[0] + u[1] * v[1] < 0;
  });
  const C = P.length >= 3 ? P : loop, out = [];
  const add = (p) => { if (!out.some(q => dist(q, p) < 0.5)) out.push(p); };
  for (let i = 0; i < C.length; i++) {
    const a = C[i], b = C[(i + 1) % C.length], k = Math.max(1, Math.round(dist(a, b) / every));
    add(a);
    for (let j = 1; j < k; j++) add([a[0] + (b[0] - a[0]) * j / k, a[1] + (b[1] - a[1]) * j / k]);
  }
  return out;
}
const GARAGE = /\b(garage|shop|workshop)\b/i;
/** The room a light belongs to though it stands just outside its outline: the
 *  indoor room of its floor that Home Assistant files it under (its area),
 *  when that outline is OWN_ROOM_MIN to OWN_ROOM_MAX metres away and a room of
 *  a higher floor is over the light (L.roomOver, readHouse's: it is under the
 *  house, not out on a deck by that room's wall). A room drawn smaller than it
 *  is leaves its lights outside the outline, and they are not outside lights
 *  (a real home's Utility, 2026-11-15: its ceiling fan drew as a grille low on a
 *  wall). Closer than OWN_ROOM_MIN it is in that room's wall or on its outside
 *  face (a fireplace blower, a light by the door). */
export const OWN_ROOM_MIN = 0.5, OWN_ROOM_MAX = 4;
/** Is an indoor room of a higher floor over this light? (rooms: the whole house's.) */
function roomOver(L, rooms){
  return rooms.some(r => !r.outdoor && r.floor.elev > L.floor.elev + 1e-6 && inPoly(L.x, L.y, r.pts));
}
export function ownRoom(L, rooms){
  const name = L && L.l && L.l.area_name;
  if (!name || !L.roomOver || !L.floor || L.floor.outdoor) return null;
  const r = (rooms || []).find(q => q.name === name && !q.outdoor && q.floor && q.floor.id === L.floor.id);
  if (!r || inPoly(L.x, L.y, r.pts)) return null;
  let d = Infinity;
  for (let i = 0; i < r.pts.length; i++) {
    const a = r.pts[i], b = r.pts[(i + 1) % r.pts.length];
    d = Math.min(d, segDist(L.x, L.y, a[0], a[1], b[0], b[1])[0]);
  }
  return d >= OWN_ROOM_MIN && d <= OWN_ROOM_MAX ? r : null;
}
// The lights that hang from a ceiling (a covered patio's: from what covers it).
const CEILING_KINDS = new Set(["pot", "pot_ring", "pendant", "fan", "chandelier"]);
/** The kind a light is drawn as: its own (L.kind), with the perimeter family
 *  settled by its room — pots on a deck or patio (at floor level, along its
 *  edge), else a cove — and a run round no room only its light. */
export function drawnKind(L, ctx){
  const k = KINDS.has(L.kind) || L.kind === "perimeter" ? L.kind : "glow";
  if (k !== "perimeter" && k !== "pot_ring" && k !== "cove") return k;
  const room = roomAt((ctx && ctx.rooms) || [], L.x, L.y) || ownRoom(L, (ctx && ctx.rooms) || []);
  if (!room) return "glow";
  return k === "perimeter" ? (room.outdoor || L.floor.outdoor ? "pot_ring" : "cove") : k;
}

/** The parts of one fixture, by kind (drawnKind): bulbs (lit when on, shaded
 *  when off; `hideOff`: hidden while off, as a hidden tape is), housings
 *  (never lit), halos (a small glow), washes (light on a wall, a counter or
 *  the floor: a quad from a line, `a` half its length and `b` how far the
 *  light spreads from it, both [x, up, y]; `fixed` ones stay where the light
 *  lands when the fixture is raised), pools of light on the floor below and
 *  the points a press finds it by — plain numbers in plan metres, heights
 *  above its floor. `wall`: the wall piece it hangs on (it hides while that
 *  wall is cut away, as wall things do in the Sims; a bulb or wash can carry
 *  its own). kf: how much real lamp light it throws (0 = glow only). spin: a
 *  fan's blades (housings), turned while it runs. */
export function fixtureParts(L, ctx){
  if (L.run) return runParts(L, ctx);                        // laid out with the Strip tool
  const fl = L.floor, rooms = ctx.rooms || [], pieces = ctx.pieces || [];
  // Its room: the one it stands in, else the one it belongs to from just outside its outline (ownRoom), under
  // that room's ceiling.
  const stands = roomAt(rooms, L.x, L.y), room = stands || ownRoom(L, rooms), kind = drawnKind(L, ctx);
  const ceil = (stands || !room ? ceilAt(rooms, fl, L.x, L.y) : Math.max(fl.h, num(room.h) ?? fl.h)) - SLAB_T;
  // in: inside an indoor room. out: on a deck, patio or outdoor floor. none:
  // in no room, i.e. on the outside of the building.
  const where = fl.outdoor ? "out" : !room ? "none" : room.outdoor ? "out" : "in";
  const outdoor = where !== "in";
  // Pots on a covered patio hang from what covers their spot (readRooms
  // covers, ceil); on an open deck or patio, or past the cover's edge, there
  // is no ceiling: set into the floor.
  const roofed = outdoor && !!room && !!room.covered && !fl.outdoor && SURF.coverAt(room.covers, L.x, L.y) !== null;
  const sunk = outdoor && !roofed;
  const align = L.fp && L.fp.la >= 0.9 ? unit(L.fp.a) : null;
  const snap = outdoor ? nearestWall(pieces, L.x, L.y, where === "none" ? 2.5 : 1.5, true, align) : null;
  const onGround = fl.elev <= (ctx.ground || 0) + 0.5;
  const P = { kind, where, bulbs: [], housings: [], halos: [], washes: [], pools: [], picks: [], poolH: 0.014, kf: 1, wall: null, spin: null,
              // A ceiling light under a covered patio's cover: seen from above only on
              // its floor (the view adds a press and a mark there, under each bulb).
              ...(roofed && CEILING_KINDS.has(kind) ? { under: true } : {}) };
  // Nothing out there to light, unless it is the ground (just above the
  // ground plane, which lies under the lowest slab).
  if (where === "none") P.poolH = onGround ? (ctx.ground || 0) - SLAB_T - 0.008 - fl.elev : null;
  const bulb = (prim, x, y, h, sx, sy, sz, yaw = 0, off = OFF.white, more = null) => P.bulbs.push({ prim, x, y, h, sx, sy, sz, yaw, off, ...more });
  const house = (x, y, h, sx, sy, sz, yaw, col) => P.housings.push({ x, y, h, sx, sy, sz, yaw, col });
  const halo = (x, y, h, cls) => P.halos.push({ x, y, h, cls });
  const pool = (at, shape) => P.pools.push({ at, ...shape });
  const wash = (x, y, h, a, b, tex, more = null) => P.washes.push({ x, y, h, a, b, tex, fixed: false, wall: null, ...more });
  // A run: pressed anywhere along it.
  const along = (x, y, h, dir, len) => {
    const n = Math.max(1, Math.round(len / 0.6));
    for (let i = 0; i < n; i++) { const t = ((i + 0.5) / n - 0.5) * len; P.picks.push({ x: x + dir[0] * t, y: y + dir[1] * t, h }); }
  };
  // Light down (span > 0) or up a wall face, from a line on it.
  const wallWash = (w, cx, cy, h, dir, len, span, tex = "fade", more = null) =>
    wash(cx + w.n[0] * 0.006, cy + w.n[1] * 0.006, h, [dir[0] * len / 2, 0, dir[1] * len / 2], [0, -span, 0], tex, { wall: w.pc, ...more });
  const { x, y, fp } = L;
  const at = (k) => mountHeight(k, ceil);
  // How wide a light's pool is, from how high it hangs.
  const poolR = (h, k = 0.38) => ring(clamp(h * k, 0.55, 1.6));
  switch (kind) {
    case "pot": {
      if (where === "none" && snap && !snap.rail) {          // soffit pots: a row just outside the wall, under the eave
        const len = fp ? fp.la : 0, n = clamp(Math.round(len / 1.25), 1, 6);
        for (let i = 0; i < n; i++) {
          const t = ((i + 0.5) / n - 0.5) * len, px = snap.x + snap.dir[0] * t + snap.n[0] * 0.35, py = snap.y + snap.dir[1] * t + snap.n[1] * 0.35;
          bulb("puck", px, py, at("pot"), 0.075, 0.024, 0.075); halo(px, py, ceil - 0.05, "s");
          pool([px + snap.n[0] * 0.4, py + snap.n[1] * 0.4], ring(0.9));
        }
      } else {
        const h = sunk ? 0.015 : at("pot");                  // open decks and patios have no ceiling: set into the floor
        for (const [dx, dy] of grid(fp, 1.25, 5)) {
          bulb("puck", x + dx, y + dy, h, 0.075, 0.024, 0.075); halo(x + dx, y + dy, sunk ? 0.05 : h - 0.04, "s");
          pool([x + dx, y + dy], sunk ? ring(0.5) : poolR(h));
        }
      }
      P.kf = 1.25;
      break;
    }
    case "pot_ring": {                                       // pots round the room, each its own; no bar between them
      const deck = sunk;
      const want = deck ? 0.25 : L.marginM !== null && L.marginM >= 0.3 ? Math.min(L.marginM, 1.2) : 0.6;
      const loop = offsetPolygonInward(room.pts, Math.min(want, room.spot.r * 0.85));
      const h = deck ? 0.012 : at("pot_ring");
      for (const [px, py] of ringSpots(loop, deck ? 1.3 : 1.35)) {
        bulb("puck", px, py, h, deck ? 0.05 : 0.07, 0.022, deck ? 0.05 : 0.07);
        halo(px, py, deck ? 0.05 : h - 0.04, "s");
        pool([px, py], deck ? ring(0.5) : poolR(h));
        // A pot near a wall: a soft scallop of light down it.
        const w = deck ? null : nearestWall(pieces, px, py, 0.7);
        if (w) wallWash(w, w.x, w.y, ceil - 0.01, w.dir, 0.8, 1.2, "scallop");
      }
      P.kf = deck ? 0.6 : 1.25;
      break;
    }
    case "cove": {                                           // tape hidden at the top of the walls: no bulbs, no dots
      const deck = room.outdoor || fl.outdoor;               // on a deck: along its edge, at floor level
      const loop = offsetPolygonInward(room.pts, deck ? 0.12 : 0.02);
      const h = deck ? 0.03 : ceil - 0.012;
      for (let i = 0; i < loop.length; i++) {
        const a = loop[i], b = loop[(i + 1) % loop.length], len = dist(a, b);
        if (len < 0.05) continue;
        const d = unit([b[0] - a[0], b[1] - a[1]]), mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
        const w = deck ? null : nearestWall(pieces, mx, my, 0.5);
        bulb("box", mx, my, h, len, 0.018, 0.018, yawOf(d), OFF.strip, { hideOff: true, wall: w ? w.pc : null });
        if (deck) {                                          // a glow on the deck, inward
          const n = perp(d), into = inPoly(mx + n[0] * 0.3, my + n[1] * 0.3, room.pts) ? n : [-n[0], -n[1]];
          wash(mx, my, 0.016, [d[0] * len / 2, 0, d[1] * len / 2], [into[0] * 0.55, 0, into[1] * 0.55], "fade", { fixed: true });
        } else wash(mx, my, ceil - 0.006, [d[0] * len / 2, 0, d[1] * len / 2], [0, -0.45, 0], "fade", { wall: w ? w.pc : null });
        along(mx, my, h, d, len);
      }
      if (!deck) pool([room.spot.x, room.spot.y], ring(Math.min(3, Math.max(1.2, room.spot.r * 1.6))));
      P.kf = 0.8;
      break;
    }
    case "strip": case "valance": case "undercab": case "kick": case "tv": {
      let dir = fp && fp.la >= 0.4 ? unit(fp.a) : null, len = fp && fp.la >= 0.4 ? fp.la : kind === "tv" ? 1.0 : 0.6;
      let cx = x, cy = y, h, n = null, w = null;
      if (!outdoor) {
        // On the wall of its room it runs along when one is within WALL_NEAR; further than that it stays where it was
        // placed (2026-11-13: "leave things where placed unless very close". Before, however far: a strip
        // placed over an island was drawn on a wall three metres away, and a press on what was seen missed it).
        w = roomWall(pieces, room, x, y, dir, WALL_NEAR);
        h = at(kind);
      } else if (snap) {                                       // along the deck rail, or the outside of the wall
        w = snap;
        h = kind === "kick" ? 0.1 : snap.rail ? RAIL_H + 0.03 : where === "none" ? ceil - 0.15 : 2.2;
      } else h = kind === "kick" ? 0.1 : 0.05;                 // nothing to hang it on: a ground strip
      if (w) { dir = w.dir; cx = w.x; cy = w.y; n = w.n; if (!w.rail) P.wall = w.pc; }
      // On a deck rail, no further than the rail itself: a strip longer than
      // its run, or hanging off its end, ran on past the glass and round no
      // corner, a second top rail out in the air (a real wall screen, 2026-11-05).
      if (w && w.rail) ({ x: cx, y: cy, len } = onRail(w, cx, cy, len));
      dir = dir || unit(isoToPlan(Math.cos(L.rot * Math.PI / 180), Math.sin(L.rot * Math.PI / 180)));
      n = n || perp(dir);
      const hideOff = kind !== "strip" && kind !== "valance";  // tape under a cabinet, at the floor, behind a TV: unseen when off
      bulb("box", cx, cy, h, len, 0.022, 0.022, yawOf(dir), OFF.strip, { hideOff });
      const flat = (hh, span) => wash(cx, cy, hh, [dir[0] * len / 2, 0, dir[1] * len / 2], [n[0] * span, 0, n[1] * span], "fade", { fixed: true });
      if (w && !w.rail) {
        if (kind === "strip" || kind === "valance") {
          wallWash(w, cx, cy, h, dir, len, Math.min(kind === "valance" ? 1.1 : 0.9, h - 0.05));
          if (ceil - h > 0.05) wallWash(w, cx, cy, h, dir, len, -(ceil - h - 0.01));
        } else if (kind === "undercab") { wallWash(w, cx, cy, h, dir, len, Math.max(0.1, h - 0.9)); flat(0.91, 0.6); }
        else if (kind === "tv") wash(cx + n[0] * 0.006, cy + n[1] * 0.006, h - 0.5, [dir[0] * (len / 2 + 0.4), 0, dir[1] * (len / 2 + 0.4)], [0, 1.0, 0], "round", { wall: w.pc });
      }
      if (kind === "kick") flat(0.016, 0.6);
      else if (kind === "strip" || kind === "valance" || (w && w.rail) || !w) {
        pool([cx + n[0] * 0.5, cy + n[1] * 0.5], { a: [dir[0] * (len / 2 + 0.4), dir[1] * (len / 2 + 0.4)], b: [n[0] * 0.8, n[1] * 0.8] });
      }
      along(cx, cy, h, dir, len);
      P.kf = { strip: 0.8, valance: 0.8, undercab: 0.45, kick: 0.3, tv: 0.35 }[kind];
      break;
    }
    case "string": {                                         // string lights not laid out yet: one swag along its marker
      const dir = fp && fp.la >= 0.4 ? unit(fp.a) : unit(isoToPlan(Math.cos(L.rot * Math.PI / 180), Math.sin(L.rot * Math.PI / 180)));
      const len = fp && fp.la >= 0.4 ? fp.la : 2, h = outdoor ? 2.3 : Math.min(at("string"), ceil - 0.3);
      return runParts({ ...L, run: { pts: [[x - dir[0] * len / 2, y - dir[1] * len / 2, h], [x + dir[0] * len / 2, y + dir[1] * len / 2, h]],
                                     face: "room", loop: false } }, ctx);
    }
    case "track": {                                          // a dark rail, small heads, each aimed into the room
      const dir = fp && fp.la >= 0.5 ? unit(fp.a) : unit(isoToPlan(Math.cos(L.rot * Math.PI / 180), Math.sin(L.rot * Math.PI / 180)));
      const len = Math.max(fp ? fp.la : 0, 1.5), h = outdoor ? 2.2 : at("track"), top = outdoor ? 2.3 : ceil - 0.02;
      house(x, y, top, len, 0.03, 0.04, yawOf(dir), "#2f343a");
      const n = Math.max(2, Math.round(len / 0.6));
      for (let i = 0; i < n; i++) {
        const t = ((i + 0.5) / n - 0.5) * len, hx = x + dir[0] * t, hy = y + dir[1] * t;
        bulb("dome", hx, hy, h, 0.035, 0.08, 0.035, 0, OFF.body);
        halo(hx, hy, h - 0.08, "s");
        const to = room ? [room.spot.x - hx, room.spot.y - hy] : [0, 0], d = Math.hypot(to[0], to[1]);
        const aim = d > 0.3 ? unit(to) : null, reach = aim ? Math.min(0.9, d) : 0;
        pool([hx + (aim ? aim[0] * reach : 0), hy + (aim ? aim[1] * reach : 0)],
          aim ? { a: [aim[0] * 0.6, aim[1] * 0.6], b: [-aim[1] * 0.42, aim[0] * 0.42] } : ring(0.5));
      }
      P.kf = 0.9;
      break;
    }
    case "tube": {                                           // a long box, a white underside; in a garage, hung on chains
      const dir = fp && fp.la >= 0.5 ? unit(fp.a) : unit(isoToPlan(Math.cos(L.rot * Math.PI / 180), Math.sin(L.rot * Math.PI / 180)));
      const len = fp ? clamp(fp.la, 0.6, 2.4) : 1.2, yaw = yawOf(dir);
      const hung = !outdoor && room && GARAGE.test(room.name), h = outdoor ? 2.3 : hung ? ceil - 0.3 : at("tube");
      house(x, y, h + 0.035, len, 0.07, 0.14, yaw, "#9aa1a8");
      if (hung) for (const s of [-0.35, 0.35]) house(x + dir[0] * len * s, y + dir[1] * len * s, ceil - 0.15, 0.01, 0.3, 0.01, 0, "#5b6168");
      bulb("box", x, y, h - 0.006, len * 0.97, 0.012, 0.11, yaw, OFF.diffuser);
      pool([x, y], { a: [dir[0] * (len / 2 + 0.6), dir[1] * (len / 2 + 0.6)], b: [-dir[1] * 1.1, dir[0] * 1.1] });
      along(x, y, h, dir, len);
      break;
    }
    case "fan": {
      if (where === "none" && snap && !snap.rail) {          // a fan entity inside a wall (a fireplace blower): a grille
        bulb("box", snap.x, snap.y, 0.45, 0.32, 0.18, 0.03, yawOf(snap.dir), OFF.screen);
        halo(snap.x + snap.n[0] * 0.05, snap.y + snap.n[1] * 0.05, 0.45, "s");
        P.wall = snap.pc; P.kf = 0;
        break;
      }
      const span = fp && fp.la >= 0.9 ? clamp(fp.la, 0.9, 1.6) : 1.3;
      const yaw0 = fp ? yawOf(fp.a) : 0;
      house(x, y, ceil - 0.12, 0.03, 0.24, 0.03, 0, "#e7e3dc");                          // downrod
      house(x, y, ceil - 0.3, 0.22, 0.12, 0.22, yaw0, "#e7e3dc");                       // motor
      const bl = span / 2 - 0.11, r = 0.11 + bl / 2, blades = [];
      for (let k = 0; k < 4; k++) {
        const a = -yaw0 + k * Math.PI / 2, d = [Math.cos(a), Math.sin(a)];
        blades.push({ i: P.housings.length, a, r });
        house(x + d[0] * r, y + d[1] * r, ceil - 0.31, bl, 0.012, 0.13, yawOf(d), "#a88560");
      }
      P.spin = { x, y, blades };
      bulb("dome", x, y, at("fan"), 0.11, 0.09, 0.11);
      halo(x, y, at("fan") - 0.06, "m");
      pool([x, y], poolR(at("fan"), 0.6));
      break;
    }
    case "pendant": {
      house(x, y, ceil - 0.3, 0.012, 0.6, 0.012, 0, "#2f343a");
      bulb("dome", x, y, at("pendant"), 0.2, 0.16, 0.2);
      halo(x, y, at("pendant") - 0.12, "m");
      pool([x, y], ring(1.2));
      break;
    }
    case "chandelier": {
      const h = at("chandelier");
      house(x, y, ceil - 0.25, 0.015, 0.5, 0.015, 0, "#2f343a");
      bulb("sphere", x, y, h, 0.07, 0.07, 0.07);
      for (let k = 0; k < 6; k++) { const a = k * Math.PI / 3; bulb("sphere", x + Math.cos(a) * 0.32, y + Math.sin(a) * 0.32, h - 0.05, 0.045, 0.06, 0.045); }
      halo(x, y, h - 0.05, "l");
      pool([x, y], ring(2.2));
      break;
    }
    case "sconce": case "vanity": {                          // a plate on the wall, light fanning up and down it
      const w = room && !outdoor ? roomWall(pieces, room, x, y, null, WALL_NEAR) : nearestWall(pieces, x, y, 1.5);
      const px = w ? w.x : x, py = w ? w.y : y, h = at(kind), dir = w ? w.dir : [1, 0];
      if (w) P.wall = w.pc;
      if (kind === "vanity") bulb("box", px, py, h, 0.6, 0.08, 0.06, yawOf(dir));
      else bulb("sphere", px, py, h, 0.09, 0.13, 0.05, yawOf(dir));
      halo(px, py, h, "s");
      if (w) {
        wallWash(w, px, py, h, dir, kind === "vanity" ? 0.9 : 0.6, kind === "vanity" ? 1.0 : 0.7, "scallop");
        if (kind === "sconce") wallWash(w, px, py, h, dir, 0.6, -Math.min(0.7, ceil - h - 0.01), "scallop");
      }
      pool(w ? [px + w.n[0] * 0.5, py + w.n[1] * 0.5] : [px, py], ring(kind === "vanity" ? 0.9 : 1.0));
      break;
    }
    case "spot": {
      if (outdoor && snap && !snap.rail) {                   // on the outside wall, aimed out
        const h = where === "none" ? Math.min(2.5, ceil - 0.1) : 2.5;
        P.wall = snap.pc;
        bulb("dome", snap.x, snap.y, h, 0.06, 0.09, 0.06, yawOf(snap.dir), OFF.body);
        halo(snap.x, snap.y, h - 0.09, "s");
        pool([snap.x + snap.n[0] * 2.5, snap.y + snap.n[1] * 2.5], { a: [snap.n[0] * 1.6, snap.n[1] * 1.6], b: [snap.dir[0] * 1.1, snap.dir[1] * 1.1] });
      } else {
        const h = outdoor ? 0.3 : at("spot");
        bulb("dome", x, y, h, 0.06, 0.09, 0.06, 0, OFF.body);
        halo(x, y, h - 0.1, "s");
        pool([x, y], ring(0.9));
      }
      break;
    }
    case "led": {   // a status light on a device: a pin-head dot, only while lit; it lights nothing
      const w = nearestWall(pieces, x, y, 0.6), h = at("led");
      if (w) P.wall = w.pc;
      bulb("sphere", w ? w.x : x, w ? w.y : y, h, 0.022, 0.022, 0.022, 0, OFF.screen, { hideOff: true });
      halo(w ? w.x : x, w ? w.y : y, h, "s");
      P.kf = 0;
      break;
    }
    case "lamp": {  // a glowing body standing on a stand, a small pool round it
      const h = at("lamp");
      house(x, y, 0.01, 0.22, 0.02, 0.22, 0, OFF.body);
      house(x, y, h / 2, 0.025, h, 0.025, 0, OFF.body);
      bulb("puck", x, y, h + 0.13, 0.13, 0.26, 0.13, 0, OFF.body);
      halo(x, y, h + 0.13, "s");
      pool([x, y], ring(1.1));
      P.kf = 0.6;
      break;
    }
    case "panel": { // a flat panel on its wall, its face glowing
      const w = room && !outdoor ? roomWall(pieces, room, x, y, null, WALL_NEAR) : nearestWall(pieces, x, y, 1.6);
      const wide = fp ? clamp(fp.la, 0.3, 2) : 0.5, h = at("panel");
      if (w) {
        P.wall = w.pc;
        bulb("box", w.x, w.y, h, wide, 0.32, 0.025, yawOf(w.dir), OFF.screen);
        wash(w.x + w.n[0] * 0.008, w.y + w.n[1] * 0.008, h - 0.45, [w.dir[0] * (wide / 2 + 0.35), 0, w.dir[1] * (wide / 2 + 0.35)], [0, 0.9, 0], "round", { wall: w.pc });
      } else {
        house(x, y, 0.5, 0.025, 1.0, 0.025, 0, OFF.body);
        bulb("box", x, y, 1.15, wide, 0.32, 0.025, 0, OFF.screen);
        halo(x, y, 1.15, "s");
      }
      P.kf = 0.25;
      break;
    }
    case "accent": {  // a few LEDs in an object: a small puck that glows, lighting nothing else
      bulb("puck", x, y, at("accent"), 0.05, 0.03, 0.05, 0, OFF.body);
      halo(x, y, at("accent"), "s");
      P.kf = 0;
      break;
    }
    case "glow": {  // not sure what it is: a small plain point and its pool, nothing invented
      const h = where === "in" ? at("glow") : where === "out" ? 2.0 : Math.min(2.2, ceil - 0.1);
      bulb("sphere", x, y, h, 0.035, 0.035, 0.035);
      halo(x, y, h, "s");
      pool([x, y], fp ? growPara(fp, 0.35) : poolR(h, 0.45));
      P.kf = 0.9;
      break;
    }
    default: {   // "fixture": a ceiling light the person or its name says it is
      if (outdoor) {
        const long = fp && fp.la >= 0.9 && fp.la / Math.max(fp.lb, 0.05) >= 3.2;
        if (snap && !snap.rail) {                            // on the outside of the wall: a porch light, or a bar under the eave
          const hh = long ? (where === "none" ? ceil - 0.15 : 2.2) : 2.0;
          P.wall = snap.pc;
          if (long) {
            bulb("box", snap.x, snap.y, hh, fp.la, 0.05, 0.06, yawOf(snap.dir));
            wallWash(snap, snap.x, snap.y, hh, snap.dir, fp.la, Math.min(1.2, hh - 0.1));
            along(snap.x, snap.y, hh, snap.dir, fp.la);
          } else { bulb("sphere", snap.x, snap.y, hh, 0.08, 0.11, 0.08, yawOf(snap.dir)); halo(snap.x, snap.y, hh, "m"); }
          pool([snap.x + snap.n[0] * 0.5, snap.y + snap.n[1] * 0.5],
            long ? { a: [snap.dir[0] * (fp.la / 2 + 0.5), snap.dir[1] * (fp.la / 2 + 0.5)], b: [snap.n[0] * 1.0, snap.n[1] * 1.0] } : ring(1.4));
        } else if (snap) {                                   // a post light on the deck rail
          house(snap.x, snap.y, RAIL_H + 0.12, 0.05, 0.24, 0.05, 0, "#3a4047");
          bulb("sphere", snap.x, snap.y, RAIL_H + 0.3, 0.07, 0.07, 0.07); halo(snap.x, snap.y, RAIL_H + 0.3, "m");
          pool([snap.x, snap.y], ring(1.4));
        } else {                                             // free-standing: a bollard
          house(x, y, 0.3, 0.06, 0.6, 0.06, 0, "#3a4047"); bulb("sphere", x, y, 0.65, 0.07, 0.07, 0.07); halo(x, y, 0.65, "m");
          pool([x, y], ring(1.4));
        }
      } else if (fp && fp.la >= 0.9 && fp.la / Math.max(fp.lb, 0.05) >= 3.2) {   // a long fixture: a linear bar
        const dir = unit(fp.a);
        bulb("box", x, y, ceil - 0.03, fp.la, 0.05, clamp(fp.lb, 0.08, 0.3), yawOf(dir));
        along(x, y, ceil - 0.03, dir, fp.la);
        pool([x, y], growPara(fp, 0.55));
      } else if (fp && fp.lb >= 0.9) {                                           // an area: a few fixtures across it
        for (const [dx, dy] of grid(fp, 2.0, 3)) { bulb("dome", x + dx, y + dy, at("fixture"), 0.15, 0.08, 0.15); halo(x + dx, y + dy, ceil - 0.12, "m"); }
        pool([x, y], growPara(fp, 0.55));
      } else {
        bulb("dome", x, y, at("fixture"), 0.16, 0.09, 0.16);
        halo(x, y, ceil - 0.12, "m");
        pool([x, y], poolR(ceil, 0.65));
      }
    }
  }
  return P;
}

/** A light laid out with the Strip tool (L.run: its points on its floor,
 *  live_aboard_runs.js placed). A strip is one tape all along its run, each
 *  turn mitred closed (never a row of dots), with its light where it faces,
 *  stretch by stretch: up the wall and onto the ceiling (a cove), down the
 *  wall onto the counter or the floor (under the cabinets), a pool in the
 *  room, or a halo on the wall behind (a TV). A string of lights is its wire
 *  hanging in a swag between its points and a bulb every so often, each with
 *  its own glow, shaded when off. The stretches that are only wire (gaps)
 *  are never lit. Parts as fixtureParts gives them; a bulb or a housing can
 *  carry its own matrix (`mat`, the floor's frame) for a sloped stretch. */
// A string's bulb (its radius) and wire (its thickness), m: drawn to be seen from across the house, not to scale (the owner,
// 2026-11-14, "the Christmas lights need to be more visible": a 5 cm bulb on a 6 mm dark wire was under 3 px at the
// roof's edge on the wall screen).
export const STRING_BULB_R = 0.07, STRING_WIRE = 0.025;
export function runParts(L, ctx){
  const fl = L.floor, rooms = ctx.rooms || [], pieces = ctx.pieces || [], run = L.run;
  const kind = KINDS.has(L.kind) ? L.kind : "strip", str = kind === "string", face = RUNS.FACES.includes(run.face) ? run.face : "room";
  const pts = run.pts, mid0 = pts[Math.floor(pts.length / 2)], room = roomAt(rooms, mid0[0], mid0[1]);
  const ceil = ceilAt(rooms, fl, mid0[0], mid0[1]) - SLAB_T;
  const where = fl.outdoor ? "out" : !room ? "none" : room.outdoor ? "out" : "in";
  const onGround = fl.elev <= (ctx.ground || 0) + 0.5;
  const P = { kind, where, run: true, bulbs: [], housings: [], halos: [], washes: [], pools: [], picks: [], poolH: 0.014,
              kf: str ? 0.6 : { up: 0.8, down: 0.45, room: 0.8, wall: 0.35 }[face], wall: null, spin: null };
  if (where === "none") P.poolH = onGround ? (ctx.ground || 0) - SLAB_T - 0.008 - fl.elev : null;
  const wash = (c, h, a, b, tex, more = null) => P.washes.push({ x: c[0], y: c[1], h, a, b, tex, fixed: false, wall: null, ...more });
  const pool = (at, shape) => P.pools.push({ at, ...shape });
  const gaps = new Set(run.gaps || []), all = RUNS.stretches(pts, run.loop), st = all.filter(q => !gaps.has(q.i));
  // Into the room from a stretch: off the wall it is on, else away from the
  // piece it is on, else in from a loop, else toward the room's middle.
  const flat = pts.map(q => [q[0], q[1]]), side = run.loop ? Math.sign(signedArea(flat)) : 0;
  const into = (q, d, w) => {
    if (w) return w.n;
    if (!d) return [1, 0];
    const n = perp(d), m = [(q.a[0] + q.b[0]) / 2, (q.a[1] + q.b[1]) / 2];
    const c = L.pieceAt || (side ? null : room ? [room.spot.x, room.spot.y] : null);
    if (L.pieceAt) return (m[0] - c[0]) * n[0] + (m[1] - c[1]) * n[1] >= 0 ? n : [-n[0], -n[1]];
    if (side) return side > 0 ? n : [-n[0], -n[1]];
    if (c) return (c[0] - m[0]) * n[0] + (c[1] - m[1]) * n[1] >= 0 ? n : [-n[0], -n[1]];
    return n;
  };
  // The surface a downward light lands on: the top of a piece under it, else
  // a counter (under the cabinets), else the floor.
  const below = (x, y, h) => {
    let top = null;
    for (const p of ctx.furniture || []) {
      const s = p.recipe || {}, w = num(s.width_m) || 0.5, dd = num(s.depth_m) || 0.5, z1 = (num(p.z_m) || 0) + (num(s.height_m) || 0.5);
      const t = ((num(p.rotation) || 0) % 360) * Math.PI / 180, dx = x - (num(p.x_m) || 0), dy = y - (num(p.y_m) || 0);
      const a = dx * Math.cos(t) + dy * Math.sin(t), b = -dx * Math.sin(t) + dy * Math.cos(t);
      if (Math.abs(a) <= w / 2 && Math.abs(b) <= dd / 2 && z1 <= h - 0.03 && (top === null || z1 > top)) top = z1;
    }
    return top !== null ? top : kind === "undercab" && h > 1.0 ? 0.91 : 0;
  };
  const hideOff = RUNS.HIDDEN_OFF.has(kind), mt = str ? null : RUNS.mitres(run);
  for (const q of st) {
    const dx = q.b[0] - q.a[0], dy = q.b[1] - q.a[1], dh = q.b[2] - q.a[2], len = Math.hypot(dx, dy);
    const m = [(q.a[0] + q.b[0]) / 2, (q.a[1] + q.b[1]) / 2], h = (q.a[2] + q.b[2]) / 2, d = len > 0.01 ? [dx / len, dy / len] : null;
    const w = nearestWall(pieces, m[0], m[1], face === "wall" || face === "up" ? 0.8 : 0.3, false, d && len > 0.3 ? d : null);
    const n = into(q, d, w), onWall = !!w && Math.hypot(w.x - m[0], w.y - m[1]) < 0.3;
    const L3 = Math.hypot(len, dh);
    for (let k = 0, nP = Math.max(1, Math.round(L3 / 0.4)); k < nP; k++) {
      const f = (k + 0.5) / nP;
      P.picks.push({ x: q.a[0] + dx * f, y: q.a[1] + dy * f, h: q.a[2] + dh * f });
    }
    if (str) continue;
    const e = mt[all.indexOf(q)];
    P.bulbs.push({ prim: "box", x: m[0], y: m[1], h, sx: len, sy: RUNS.TAPE_M, sz: RUNS.TAPE_M, yaw: d ? yawOf(d) : 0, off: OFF.strip,
                   hideOff, wall: onWall ? w.pc : null, mat: RUNS.boxMatrix(q.a, q.b, RUNS.TAPE_M, e[0], e[1], n) });
    const half = [dx / 2, dh / 2, dy / 2], on = { wall: w ? w.pc : null };
    // On the wall's face: where the strip is, or the wall behind it.
    const wc = w ? [w.x + w.n[0] * 0.006, w.y + w.n[1] * 0.006] : null;
    if (face === "up") {
      const span = Math.min(1.2, ceil - Math.max(q.a[2], q.b[2]) - 0.01);
      if (wc && span > 0.05) wash(wc, h, half, [0, span, 0], "fade", on);
      if (ceil - h < 0.7) wash(wc || m, ceil - 0.006, [dx / 2, 0, dy / 2], [n[0] * 0.55, 0, n[1] * 0.55], "fade", { fixed: true });
      else if (!wc) wash(m, h + 0.01, [dx / 2, 0, dy / 2], [n[0] * 0.3, 0, n[1] * 0.3], "fade", { fixed: true });
    } else if (face === "down") {
      const surf = below(m[0] + n[0] * 0.15, m[1] + n[1] * 0.15, Math.min(q.a[2], q.b[2]));
      const span = Math.min(1.0, Math.min(q.a[2], q.b[2]) - surf - 0.01);
      if (onWall && span > 0.03) wash(wc, h, half, [0, -span, 0], "fade", on);
      const back = onWall ? 0 : 0.3, at = [m[0] - n[0] * back, m[1] - n[1] * back];
      wash(at, surf + 0.016, [dx / 2, 0, dy / 2], [n[0] * (0.6 + back), 0, n[1] * (0.6 + back)], "fade", { fixed: true });
    } else if (face === "room") {
      if (onWall) {
        wash(wc, h, half, [0, -Math.max(0.02, Math.min(0.35, h - 0.02)), 0], "fade", on);
        wash(wc, h, half, [0, Math.max(0.02, Math.min(0.35, ceil - h - 0.01)), 0], "fade", on);
      }
      if (d) pool([m[0] + n[0] * 0.6, m[1] + n[1] * 0.6], { a: [d[0] * (len / 2 + 0.3), d[1] * (len / 2 + 0.3)], b: [n[0] * 0.7, n[1] * 0.7] });
    } else if (wc) {                                          // "wall": a halo on the wall behind it
      const wn = [w.n[0], 0, w.n[1]], L2 = Math.hypot(...half) || 1, a = half.map(v => v * (1 + 0.3 / L2));
      const bx = [wn[1] * a[2] - wn[2] * a[1], wn[2] * a[0] - wn[0] * a[2], wn[0] * a[1] - wn[1] * a[0]];
      const bl = Math.hypot(...bx) || 1, b = bx.map(v => v / bl * 0.9);
      // On the wall's face, square behind the stretch's middle.
      const s = (m[0] - w.x) * w.dir[0] + (m[1] - w.y) * w.dir[1], c = [w.x + w.dir[0] * s + w.n[0] * 0.006, w.y + w.dir[1] * s + w.n[1] * 0.006];
      wash([c[0] - b[0] / 2, c[1] - b[2] / 2], h - b[1] / 2, a, b, "round", on);
    }
  }
  // Where its real light comes from (the view's lamp): the middle of what is
  // lit, off the wall into the room, the way it faces.
  if (P.picks.length) {
    let sx = 0, sy = 0, sh = 0, nx = 0, ny = 0;
    for (const q of P.picks) { sx += q.x; sy += q.y; sh += q.h; }
    const k = P.picks.length, mx = sx / k, my = sy / k, mh = sh / k;
    for (const q of st) { const d = [q.b[0] - q.a[0], q.b[1] - q.a[1]], L2 = Math.hypot(d[0], d[1]); if (L2 > 0.01) { const n = into(q, [d[0] / L2, d[1] / L2], nearestWall(pieces, (q.a[0] + q.b[0]) / 2, (q.a[1] + q.b[1]) / 2, 0.3)); nx += n[0] * L2; ny += n[1] * L2; } }
    const nl = Math.hypot(nx, ny), off = run.loop ? 0 : 0.7;
    P.lamp = [mx + (nl > 1e-6 ? nx / nl * off : 0), my + (nl > 1e-6 ? ny / nl * off : 0),
              clamp(str ? mh - 0.2 : face === "up" ? mh + 0.25 : face === "down" ? mh - 0.45 : mh, 0.15, ceil - 0.05)];
  }
  if (str) {                                                   // the wire, then a bulb every so often
    const S = RUNS.stringOf(run);
    for (const [a, b] of S.wire) {
      P.housings.push({ x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2, h: (a[2] + b[2]) / 2, sx: 0.01, sy: STRING_WIRE, sz: STRING_WIRE, yaw: 0,
                        col: "#5f6870", mat: RUNS.boxMatrix(a, b, STRING_WIRE) });
    }
    const r = STRING_BULB_R, drop = r * 1.3;                   // a bulb hangs just under the wire, a little taller than wide
    for (const [x, y, h] of S.bulbs) {
      P.bulbs.push({ prim: "sphere", x, y, h: h - drop, sx: r, sy: r * 1.3, sz: r, yaw: 0, off: "#c9c2b4" });
      P.halos.push({ x, y, h: h - drop, cls: "s" });
    }
    for (const q of st) {
      const dx = q.b[0] - q.a[0], dy = q.b[1] - q.a[1], len = Math.hypot(dx, dy);
      if (len < 0.3) continue;
      const d = [dx / len, dy / len], n = perp(d);
      pool([(q.a[0] + q.b[0]) / 2, (q.a[1] + q.b[1]) / 2], { a: [d[0] * (len / 2 + 0.3), d[1] * (len / 2 + 0.3)], b: [n[0] * 0.9, n[1] * 0.9] });
    }
  } else if (run.loop && face === "up" && room && !room.outdoor) {
    pool([room.spot.x, room.spot.y], ring(Math.min(3, Math.max(1.2, room.spot.r * 1.6))));   // a cove lights the room softly
  }
  return P;
}

// ── North and the sun ────────────────────────────────────────────────────────
// Directions come from fabric_compass.js (the bearing of the y-down fabric's
// +Y axis); the 3D view maps the fabric to the scene exactly as it maps the
// walls, plan (x, y) to world (x, ·, y).
/** Toward the sun: fabric (x, y) and up, a unit vector. */
export function sunDirection(azimuthDeg, elevationDeg, bearingDeg){
  const e = Number(elevationDeg) * Math.PI / 180, [x, y] = compassDir(azimuthDeg, bearingDeg);
  return { x: x * Math.cos(e), y: y * Math.cos(e), up: Math.sin(e) };
}
/** The camera turn (the 3D view's theta) that puts true north at the top of
 *  the screen: the camera looks along -(sin θ, cos θ) in the plan. */
export function northUpTheta(bearingDeg){
  const [x, y] = fabricCompass(bearingDeg).north;
  return Math.atan2(-x, -y);
}

// ── The compass on screen ────────────────────────────────────────────────────
// The 3D view's camera looks at its target from a yaw theta (0 = from plan +y)
// and a tilt phi (0 = straight down). At the middle of the view a level plan
// direction (x, y) shows on screen at the angle below, clockwise from
// straight up: the projection's own slope there, so the compass rose, a spun
// needle and the drawing agree in any view, not only Top.
export function screenAngleOfPlanDir(dir, theta, phi){
  const x = dir[0], y = dir[1], c = Math.cos(phi);
  const right = x * Math.cos(theta) - y * Math.sin(theta);
  const up = -c * (x * Math.sin(theta) + y * Math.cos(theta));
  return ((Math.atan2(right, up) * 180 / Math.PI) % 360 + 360) % 360;
}
/** Its inverse: the level plan direction (a unit vector) that shows on
 *  screen at alphaDeg, clockwise from straight up. */
export function planDirOfScreenAngle(alphaDeg, theta, phi){
  const a = Number(alphaDeg) * Math.PI / 180, c = Math.max(1e-6, Math.cos(phi));
  const right = Math.sin(a), along = -Math.cos(a) / c;
  const x = right * Math.cos(theta) + along * Math.sin(theta), y = -right * Math.sin(theta) + along * Math.cos(theta);
  const l = Math.hypot(x, y) || 1;
  return [x / l, y / l];
}
/** Where the compass needle points on screen for a bearing (degrees,
 *  clockwise from up)... */
export function needleAngle(bearingDeg, theta, phi){
  return screenAngleOfPlanDir(fabricCompass(bearingDeg).north, theta, phi);
}
/** ...and the bearing a needle turned to that angle means: north is the plan
 *  direction it points along (fabric_compass.js's inverse). */
export function bearingFromNeedle(alphaDeg, theta, phi){
  return bearingOfNorth(planDirOfScreenAngle(alphaDeg, theta, phi));
}

// Where the sun is, when Home Assistant has no sun.sun: the standard
// low-precision solar position (well under a degree), the same arithmetic as
// lights_map.js sunElevationDeg (the Showcase daylight), plus the azimuth.
export function solarPosition(latDeg, lonDeg, tMs){
  const r = Math.PI / 180;
  const d = tMs / 86400000 + 2440587.5 - 2451545.0;          // days since J2000
  const g = (357.529 + 0.98560028 * d) * r;                     // mean anomaly
  const q = 280.459 + 0.98564736 * d;                           // mean longitude
  const L = (q + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * r;
  const eps = (23.439 - 0.00000036 * d) * r;                    // obliquity
  const ra = Math.atan2(Math.cos(eps) * Math.sin(L), Math.cos(L));
  const dec = Math.asin(Math.sin(eps) * Math.sin(L));
  const gmst = ((18.697374558 + 24.06570982441908 * d) % 24) * 15 * r;
  const ha = gmst + lonDeg * r - ra;                            // the hour angle
  const lat = latDeg * r;
  const el = Math.asin(Math.sin(lat) * Math.sin(dec) + Math.cos(lat) * Math.cos(dec) * Math.cos(ha));
  const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(lat) - Math.sin(lat) * Math.cos(ha));
  return { azimuth: ((az / r) % 360 + 360) % 360, elevation: el / r };
}
export const SUN_DEFAULT = Object.freeze({ azimuth: 180, elevation: 45 });
/** The sun from what Home Assistant already holds: sun.sun's azimuth and
 *  elevation; else worked out from hass.config's latitude and longitude and
 *  the time; else due south, 45° up. */
export function readSun(states, config, nowMs){
  const a = states && states["sun.sun"] && states["sun.sun"].attributes;
  const az = num(a && a.azimuth), el = num(a && a.elevation);
  if (az !== null && el !== null) return { azimuth: normBearing(az), elevation: el, source: "sun" };
  const lat = num(config && config.latitude), lon = num(config && config.longitude);
  if (lat !== null && lon !== null && Number.isFinite(Number(nowMs))) return { ...solarPosition(lat, lon, Number(nowMs)), source: "computed" };
  return { ...SUN_DEFAULT, source: "default" };
}
// Day and night by the sun's elevation, civil twilight either side of the
// horizon (the Showcase ground's ambientFromElevation uses the same bounds):
// day from +6°, night below -6°, a blend between. By day the sun lights the
// house, weaker and warmer when low; at night it is off and a dim, cool
// ambient leaves the house lights to carry the scene.
export const DAY_ABOVE = 6, NIGHT_BELOW = -6;
export function sunLight(elevationDeg){
  const e = Number.isFinite(Number(elevationDeg)) ? Number(elevationDeg) : SUN_DEFAULT.elevation;
  const night = clamp((DAY_ABOVE - e) / (DAY_ABOVE - NIGHT_BELOW), 0, 1);
  const high = clamp(Math.sin(Math.max(0, e) * Math.PI / 180) / Math.sin(Math.PI / 4), 0, 1);
  return { phase: e >= DAY_ABOVE ? "day" : e <= NIGHT_BELOW ? "night" : "twilight", night,
           sun: (1 - night) * (0.3 + 0.7 * high), warm: 1 - clamp(e / 25, 0, 1) };
}

// ── The live parts: doors, windows and locks (part B) ───────────────────────
// A barrier linked to a sensor (docs/IDEA_DOOR_WINDOW_BARRIERS.md) is an
// opening: what it is comes from the sensor's own class (a window sensor, a
// door, garage door or opening sensor, a lock), else from its name and
// material as for any barrier; a linked one never stays a plain wall.
export function openingKind(b, dl){
  const k = barrierKind(b);
  if (!b || !b.linked_entity_id || k === "open") return k;
  const dc = dl && dl.device_class;
  if ((dl && dl.isLock) || /^lock\./.test(String(b.linked_entity_id))) return "door";
  if (dc === "window") return "window";
  if (dc === "door" || dc === "garage_door" || dc === "opening") return "door";
  return k === "wall" ? "door" : k;
}
// What the Atlas draws for it, read the way its barrier pass reads it
// (iso_lights.js buildIsoSVG, the door/window/lock barriers): no reading
// (barrierNoReading — offline, unknown, or no device record) is neither open
// nor closed; a lock is locked, or anything else (unlocked, jammed) — the
// one that flashes; a door or window sensor is open when "on", flipped for
// this one barrier by its invert_state; a cover (blinds) while any of it is
// open (light_codes.js openingOpen). The 3D house and the flat Atlas
// can never disagree: it is the same reading of the same record. One of
// "none", "open", "closed", "locked", "unlocked".
/** The Atlas's one "no reading" rule (offline, unknown, or no record). */
export const noReading = (dl) => barrierNoReading(dl);
export function openingState(bar, dl){
  if (barrierNoReading(dl)) return "none";
  if (dl.isLock) return dl.state === "locked" ? "locked" : "unlocked";
  return openingOpen(dl, bar && bar.invert_state) ? "open" : "closed";
}
/** Does this sensor read backwards? As the map has it: the invert_state of
 *  the map barrier linked to it (lights_map.js doorInvertOf, the Atlas's own
 *  rule), so a door the 3D file links to that sensor reads it the same way. */
export const sensorInverted = (model, eid) => !!doorInvertOf(model)[eid];
/** Can it be pressed? Only a link to a device the Atlas knows: the Atlas
 *  draws no line to press for any other (its barrier pass's hit-line). */
export const openingPressable = (dl) => !!dl;
/** The barrier as the Atlas's own click hands it to its card
 *  (lights_map.js openBarrierCard, from the hit-line's data-* fields). */
export function barrierCardOf(b){
  return { linked_entity_id: b.linked_entity_id, invert_state: !!b.invert_state, name: b.name || null,
           linked_opener_entity_id: b.linked_opener_entity_id || null, linked_lock_entity_id: b.linked_lock_entity_id || null };
}
/** Which end of an opening hinges and which way it swings. Hinged on the
 *  left and swinging in, until the 3D file says otherwise (stored: its
 *  openings[<barrier id>] — {hinge: "left" | "right", swing: "in" | "out"},
 *  part C). "In" is the indoor side: the side an indoor room is on, and for
 *  a wall between two rooms (or a barrier standing on its own) the side its
 *  wall's normal points away from. "Left" is as you stand outside, facing
 *  in. side: +1 / -1, the leaf opens toward (nx, ny) × side. */
export function openingSwing(pc, rooms, stored){
  return doorSwing(pc, rooms, stored);                       // the flat Atlas's open door asks the same rule
}

// ── The live parts: motion and air (part B) ─────────────────────────────────
// The Motion · Air colours and timing are the flat Atlas's (iso_lights.js
// buildIsoSVG keeps them inside the function, so they are copied here, the
// way light_codes.js copies MOTION_STUCK_MS; tests/test_live_aboard_use.py
// holds every copy equal to the original). Motion: active (on, or within the
// hold of its last change) pulses the active blue on a 1.6 s clock; gone
// quiet, it breathes in the colour of how long ago on a 3 s clock, stepping
// round the wheel; past six hours, nothing. Air rides the same colours by
// how bad, in bars that rise through the room.
export const MOTION_HOLD_MS = 5 * 60 * 1000;
export const MOTION_RECENT_MS = 6 * 60 * 60 * 1000;
export const MOTION_BOOT_GRACE_MS = 5 * 60 * 1000;
export const MOTION_COLOR_STOPS = [
  [0, 240], [MOTION_HOLD_MS, 180], [20 * 60 * 1000, 120], [40 * 60 * 1000, 60],
  [65 * 60 * 1000, 30], [90 * 60 * 1000, 0], [120 * 60 * 1000, 300],
];
// The SVG's own clocks and values (linear, as SMIL animates a values list).
export const MOTION_PULSE = { ms: 1600, fill: [0.55, 0.2, 0.55], ringR: [0.7, 2.4], ringA: [0.8, 0] };
export const MOTION_RECENT = { ms: 3000, op: [0.5, 0.16, 0.5] };
// degSweep, as iso_lights.js names it: a step round the colour wheel by time
// or by how bad, never a room's own colour (room_color.js is the only one).
export const motionColor = (degSweep) => `hsl(${Number(degSweep).toFixed(0)},75%,58%)`;
export const airColor = (degSweep) => `hsl(${degSweep},80%,60%)`;
/** A room's floor while its motion shows: the active pulse's own blue (the
 *  Atlas's MOTION_PULSE disc), else the ring's colour of how long ago. */
export const motionFill = (look) => (look.active ? MOTION_BLUE : motionColor(look.hue));
/** Is it active now — the Atlas's one answer (buildIsoSVG motionActive),
 *  which lights the sensor's own marker: "on", or within the hold of its
 *  last change; never offline, never a restart's restored timestamp. */
export function motionActive(l, nowMs, haStartedMs){
  if (!l || !l.isMotion) return false;
  if (l.state === "on") return true;
  if (l.state === "unavailable" || l.state === "unknown") return false;
  const lastMs = l.last_changed ? Date.parse(l.last_changed) : NaN;
  if (haStartedMs && lastMs <= haStartedMs + MOTION_BOOT_GRACE_MS) return false;
  const e = nowMs - lastMs;
  return e >= 0 && e < MOTION_HOLD_MS;
}
/** What a motion sensor's room shows (the flat Atlas's motion pass): null —
 *  nothing (no reading, a restart's restored timestamp while quiet, past six
 *  hours, on or off) — or {active, hue, elapsed}. haStartedMs:
 *  model.ha_started_at. */
export function motionLook(l, nowMs, haStartedMs){
  if (!l || !l.isMotion || l.state === "unavailable" || l.state === "unknown") return null;
  const lastMs = l.last_changed ? Date.parse(l.last_changed) : NaN;
  const boot = !!haStartedMs && lastMs <= haStartedMs + MOTION_BOOT_GRACE_MS;
  if (l.state !== "on" && boot) return null;
  const raw = nowMs - lastMs;
  const elapsed = l.state === "on" && !(raw >= 0) ? 0 : raw;
  if (!(elapsed >= 0) || elapsed >= MOTION_RECENT_MS) return null;
  const active = motionActive(l, nowMs, haStartedMs);
  let hue = MOTION_COLOR_STOPS[0][1];
  if (!active) for (const [atMs, h] of MOTION_COLOR_STOPS) { if (elapsed >= atMs) hue = h; else break; }
  return { active, hue, elapsed };
}
/** Air quality by the same colour steps, by how bad (airQualityBadness). */
export function airHue(badness){
  const hues = MOTION_COLOR_STOPS.map(s => s[1]);
  return hues[Math.min(hues.length - 1, Math.max(0, Math.floor(badness * (hues.length - 1) + 1e-9)))];
}
/** What an air-quality sensor shows: null (good, or no reading) or the
 *  rising bars — their hue, cycle (s) and opacity, as the flat Atlas draws. */
export function airLook(l){
  if (!l || !l.isAir) return null;
  const b = airQualityBadness(l);
  if (!(b > 0)) return null;
  const k = Math.min(1, b);
  return { badness: b, hue: airHue(b), dur: Number((4.5 - 2 * k).toFixed(2)), op: Number((0.14 + 0.10 * k).toFixed(2)) };
}
/** A values list played linearly over one cycle, at t ms. */
export function cycleAt(values, ms, t){
  const n = values.length - 1, p = ((Number(t) % ms) + ms) % ms / ms * n, i = Math.min(n - 1, Math.floor(p));
  return values[i] + (values[i + 1] - values[i]) * (p - i);
}
// An unlocked lock flashes (styles.css .lv-lockflash: 1 s, ease-in-out,
// #f87171 at .55 to #dc2626 at 1 and back): k 0..1, 1 at the flash's peak.
export const LOCK_FLASH = { ms: 1000, from: "#f87171", to: "#dc2626", op: [0.55, 1] };
export function lockFlashAt(t){
  const p = ((Number(t) % LOCK_FLASH.ms) + LOCK_FLASH.ms) % LOCK_FLASH.ms / LOCK_FLASH.ms, s = p < 0.5 ? p * 2 : (1 - p) * 2;
  return s * s * (3 - 2 * s);
}

// ── The live parts: sensors and readouts (part B) ───────────────────────────
// The placed sensors the 3D house draws: motion (a small sensor whose room
// pulses) and the readouts — the registry's placedReading classes, a reading
// the map draws only where the device is placed (temperature, humidity,
// air) — each at a height above its floor. Placed only, as on the Atlas
// ("only if placed like all others"); hidden ones draw nothing. The kind is
// the registry's own key (light_codes.js DEVICE_CLASSES).
export function sensorKindOf(l){
  if (!l) return null;
  const c = deviceClassOf(l);
  return c.key === "motion" || c.placedReading ? c.key : null;
}
export function readSensors(model, F, lightsByEid, hidden){
  const out = [];
  const pos = (model && model.light_positions_m) || {};
  for (const eid of Object.keys(pos).sort()) {
    const lp = pos[eid], l = lightsByEid && lightsByEid[eid], kind = sensorKindOf(l);
    if (!kind || !lp || typeof lp !== "object") continue;
    if (hidden && typeof hidden.has === "function" && hidden.has(eid)) continue;
    const fl = F.byId.get(F.canon(lp.floor_id)), x = num(lp.x_m), y = num(lp.y_m);
    if (!fl || x === null || y === null) continue;
    out.push({ eid, l, kind, floor: fl, x, y });
  }
  return out;
}
// ── What the ⋯ list calls a placed device (live_aboard_show.js) ─────────────
// Its line in "Show on this screen": a light, an LED strip (a strip's kind, or
// laid out along a run with the Strip tool, a string of bulbs aside) or a
// ceiling fan; a temperature, humidity or air readout; motion; a lock; an
// alarm (a leak, smoke, CO or gas sensor: never hidden). Anything else: null.
// stored: its record in the 3D file (lights[eid]: a kind set there, a run);
// override: the Atlas shape the person set (settings.light_shapes).
const STRIP_LINE = new Set(["strip", "valance", "undercab", "kick", "tv", "cove", "perimeter"]);
export function showKindOf(l, lp, stored, override){
  if (!l) return null;
  const c = deviceClassOf(l).key;
  if (c === "flood") return "alarm";
  if (c === "lock") return "lock";
  if (isFixture(l)) {
    const kind = storedKind(stored) || guessKind(l, footprint(lp), override);
    if (kind === "fan") return "fan";
    return STRIP_LINE.has(kind) || (RUNS.readRun(stored) && kind !== "string") ? "strip" : "light";
  }
  const k = sensorKindOf(l);
  return k === "motion" ? "motion" : k ? "readout" : null;
}
/** What the sensors are drawn from — which, where, what kind — not their state. */
export function sensorsSignature(model, lightsByEid, hidden){
  const pos = (model && model.light_positions_m) || {};
  const rows = [];
  for (const eid of Object.keys(pos).sort()) {
    const kind = sensorKindOf(lightsByEid && lightsByEid[eid]);
    if (!kind || (hidden && typeof hidden.has === "function" && hidden.has(eid))) continue;
    const p = pos[eid] || {};
    rows.push(kind === "motion" ? [eid, p.x_m, p.y_m, p.floor_id, kind, p.rotation ?? null] : [eid, p.x_m, p.y_m, p.floor_id, kind]);
  }
  return JSON.stringify(rows);
}
// Each device's height above its floor: a default by its type. Part C keeps
// a per-device height in the 3D file (devices[<entity id>].z_m); `stored` is
// that record, and is the one place it replaces the default.
export const DEVICE_Z = { motion: 2.2, temp: 1.5, humidity: 1.5, air: 1.2 };
export function deviceZ(kind, ceil, stored){
  const z = num(stored && stored.z_m);
  return clamp(z !== null ? z : (DEVICE_Z[kind] ?? 1.5), 0, DRAFT.heightLimits(ceil).device);
}
// The temperature's tint (iso_lights.js TEMP_TINT, the digits' ink): over 34
// bright orange, from 20 a slight red, under 20 a slight blue. A reading
// counts while it is fresh — given in the last hour (light_codes.js readingFresh, the flat map's own rule).
export const TEMP_WARM_AT = 20, TEMP_HOT_OVER = 34, TEMP_FRESH_MS = READING_FRESH_MS;
export const TEMP_TINT = { hot: { wash: "#f97316", ink: "#fb923c" }, warm: { wash: "#ef4444", ink: "#fca5a5" },
                           cool: { wash: "#3b82f6", ink: "#93c5fd" } };
export const tempBand = (t) => (t > TEMP_HOT_OVER ? "hot" : t >= TEMP_WARM_AT ? "warm" : "cool");
export const STALE_INK = "#94a3b8";
// The heat map (Temps picked in the class chips, as neonplan3d's climate
// view): each room's floor in its temperature, blue cool, green comfortable,
// red warm, graded between (°C).
export const HEAT_STOPS = [[16, [59, 130, 246]], [21, [34, 197, 94]], [26, [239, 68, 68]]];
export function heatColor(c){
  const S = HEAT_STOPS;
  if (!(c > S[0][0])) return rgbHex(S[0][1]);
  for (let i = 1; i < S.length; i++) {
    if (c <= S[i][0]) {
      const k = (c - S[i - 1][0]) / (S[i][0] - S[i - 1][0]);
      return rgbHex(S[i - 1][1].map((v, j) => v + (S[i][1][j] - v) * k));
    }
  }
  return rgbHex(S[S.length - 1][1]);
}
function rgbHex(c){ return "#" + c.map(v => Math.round(v).toString(16).padStart(2, "0")).join(""); }
/** A temperature record's reading in °C (its unit says °F: converted), or null. */
export function tempC(l){
  const v = l ? Number(l.temperature) : NaN;
  if (!Number.isFinite(v) || l.temperature === null) return null;
  return /f/i.test(String(l.air_unit || "")) ? (v - 32) * 5 / 9 : v;
}
/** A readout's words and colour: the Atlas's own state word (stateWordOf —
 *  "21°", "57%", "Fair", "409 ppm · Good") while it is live, in the Atlas's
 *  colours; stale or no reading, the device's code, quiet. */
export function readoutOf(l, nowMs){
  const kind = sensorKindOf(l);
  if (!kind || kind === "motion") return null;
  let live, color;
  if (kind === "air") {
    const b = airQualityBadness(l);
    live = Number.isFinite(b);
    color = !live ? STALE_INK : b > 0 ? airColor(airHue(b)) : AIR_BORDER;
  } else {
    const v = kind === "temp" ? l.temperature : l.humidity;
    live = Number.isFinite(v) && readingFresh(l, nowMs);
    color = !live ? STALE_INK : kind === "temp" ? TEMP_TINT[tempBand(Number(v))].ink : HUMIDITY_BORDER;
  }
  const w = live ? stateWordOf(l) : null;
  return { kind, live, color, text: w ? w.text : String(l.code || "—") };
}

// ── The floor badges (part B) ───────────────────────────────────────────────
// The flat Atlas numbers each plate of its stack with a badge in the plate's
// colour (iso_lights.js LAYER_PAL, the same list); a tap opens that plate's
// floor sheet, handed the plate's storey as the badge's data-z. Here: one per
// plate, at the corner of its rooms the flat badge marks (least x, most y).
export const { LAYER_PAL } = await import(`./iso_lights.js${_shared}`);
export function floorBadges(model, floorList, house){
  const floors = (floorList && floorList.length ? floorList : (model && model.floors)) || [];
  const frame = fabricFrame(model || {}, floors, 150, 0);
  const out = [];
  frame.levels.forEach((z, i) => {
    const ids = floorIdsOnSlab(frame, model, floors, z);
    const mine = (house.floors || []).filter(f => ids.has(f.id) && !f.outdoor);
    if (!mine.length) return;
    let x0 = Infinity, y1 = -Infinity;
    for (const r of house.rooms) if (mine.includes(r.floor)) for (const p of r.pts) { x0 = Math.min(x0, p[0]); y1 = Math.max(y1, p[1]); }
    if (!Number.isFinite(x0)) return;
    const fid = floorIdAtLevel(frame, model, floors, z);
    const fl = mine.find(f => f.id === fid) || mine[0];
    out.push({ z: String(z), n: i + 1, color: LAYER_PAL[i % LAYER_PAL.length], floor: fl, x: x0 - 0.6, y: y1 + 0.6,
               name: floorNameAtLevel(frame, model, floors, z) || fl.name });
  });
  return out;
}

// ── Reading it all ───────────────────────────────────────────────────────────
/** The whole house from the card's own data. floors: the registry the card
 *  holds (else model.floors); lightsByEid: the Atlas's device records (live
 *  state); hidden: the Atlas's hidden lights (a Set). Per floor: its rooms
 *  and its wall pieces, barriers spliced in (a linked one as an opening of
 *  its sensor's kind). */
export function readHouse(model, floorList, lightsByEid, hidden, overrides, gap = 0){
  const F = readFloors(model, floorList, gap);
  const rooms = readRooms(model, F), anyTall = rooms.some(r => !r.outdoor && r.h > r.floor.h + 1e-6);
  const barriers = Array.isArray(model && model.rf_barriers_m) ? model.rf_barriers_m : [];
  const kindOf = (b) => openingKind(b, lightsByEid && b && lightsByEid[b.linked_entity_id]);
  const perFloor = new Map();
  for (const fl of F.floors) {
    const mine = rooms.filter(r => r.floor === fl);
    // Under the far side of an open edge: a room of a lower floor at least
    // GUARD_DROP_M down whose floor reaches a railing's height past this one
    // (a deck on a real floor counts; the outside floor, drawn at the lowest
    // floor's level, does not). Real heights (elev0), so Explode never changes it.
    // A room's own height counts (a double-height living room under a
    // gallery on a floor of normal height).
    const looksDown = (x, y) => rooms.some(r => r.floor !== fl && !r.floor.outdoor && r.floor.elev0 < fl.elev0 - GUARD_DROP_M
                                                && r.floor.elev0 + r.h >= fl.elev0 + RAIL_H && inPoly(x, y, r.pts));
    // An indoor room upstairs standing on (x, y) at height z (deriveWalls).
    const above = (x, y, z) => rooms.some(r => r.floor !== fl && !r.floor.outdoor && !r.outdoor && r.floor.elev0 > fl.elev0 + 0.5
                                               && r.floor.elev0 <= z + 0.05 && inPoly(x, y, r.pts));
    // A room of another floor whose outline runs along (x, y) — inside it
    // at (xi, yi), outside it at (xo, yo) — with nothing beside it on its own
    // floor: its outside wall is on that line too (deriveWalls). Only in a
    // house with a room taller than its floor; any other is drawn as before.
    const onLine = (r, xi, yi, xo, yo) => r.floor !== fl && !r.floor.outdoor && !r.outdoor && inPoly(xi, yi, r.pts) && !inPoly(xo, yo, r.pts)
      && !rooms.some(q => q !== r && q.floor === r.floor && !q.outdoor && inPoly(xo, yo, q.pts));
    const facade = anyTall ? {
      upper: (xi, yi, xo, yo) => rooms.filter(r => r.floor.elev0 > fl.elev0 + 0.5 && onLine(r, xi, yi, xo, yo))
        .sort((a, b) => a.floor.elev0 - b.floor.elev0)[0] || null,
      lower: (xi, yi, xo, yo) => rooms.find(r => r.floor.elev0 < fl.elev0 - 0.5 && r.h > r.floor.h + 1e-6 && onLine(r, xi, yi, xo, yo)) || null,
    } : null;
    // An Open (Loft) edge of floor `of` running along (x, y) (settleWalls).
    const openAt = (of, x, y, d) => barriers.some(b => b && b.material === "open" && F.canon(b.floor_id) === of.id && Array.isArray(b.points_m)
      && b.points_m.some((p, i) => { const q = b.points_m[i + 1]; return Array.isArray(p) && Array.isArray(q) && num(p[0]) !== null && num(q[0]) !== null
        && segDist(x, y, Number(p[0]), Number(p[1]), Number(q[0]), Number(q[1]))[0] < BAR_TOL + d; }));
    const pieces = applyBarriers(fl, settleWalls(fl, deriveWalls(fl, mine, F.ground, above, facade), rooms, openAt), barriers, F.canon, kindOf, looksDown);
    perFloor.set(fl, { rooms: mine, pieces });
  }
  return { floors: F.floors, byId: F.byId, canon: F.canon, canonAt: F.canonAt, ground: F.ground, rooms, perFloor,
           lights: readLights(model, F, lightsByEid, hidden, overrides).map(L => (roomOver(L, rooms) ? { ...L, roomOver: true } : L)),
           sensors: readSensors(model, F, lightsByEid, hidden) };
}

/** A reading's walls to cut into: each floor's pieces copied, so what is
 *  cut in (live_aboard_draft.js applyOpenings) never changes the reading
 *  the 3D view keeps for its next draw. */
export function readingCopy(h){
  const perFloor = new Map();
  for (const [fl, per] of h.perFloor) perFloor.set(fl, { rooms: per.rooms, pieces: per.pieces.map(pc => ({ ...pc })) });
  return { ...h, perFloor };
}

/** What the house shell is drawn from — floors, rooms and their colours,
 *  barriers, and what each linked barrier's sensor is (it decides door or
 *  window) — as one string: the same string, nothing to rebuild. */
export function shellSignature(model, floorList, lightsByEid){
  const m = model || {};
  const linked = (Array.isArray(m.rf_barriers_m) ? m.rf_barriers_m : []).filter(b => b && b.linked_entity_id).map(b => {
    const dl = lightsByEid && lightsByEid[b.linked_entity_id];
    return dl ? (dl.isLock ? "lock" : String(dl.device_class || "")) : null;
  });
  return JSON.stringify([floorList || m.floors || [], m.floor_elevations || {}, m.room_geometry_m || {},
    m.room_meta || {}, m.rf_barriers_m || [], linked]);
}
/** What the fixtures are drawn from — which lights, where, how big, their
 *  shapes and the shapes the person set — but not their state, which is
 *  painted on every poll instead. */
export function lightsSignature(model, lightsByEid, hidden, overrides){
  const pos = (model && model.light_positions_m) || {};
  const rows = [];
  for (const eid of Object.keys(pos).sort()) {
    const l = lightsByEid && lightsByEid[eid];
    if (!isFixture(l) || (hidden && typeof hidden.has === "function" && hidden.has(eid))) continue;
    const p = pos[eid] || {};
    rows.push([eid, p.x_m, p.y_m, p.floor_id, p.width_cm, p.height_cm, p.rotation, p.margin_cm, l.shape, (overrides && overrides[eid]) || null]);
  }
  return JSON.stringify(rows);
}
