// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md): furniture's rules,
// as plain numbers (P2 Furnish). No three.js, no page: the Furnish tool
// (live_aboard_furnish.js) and the view call these, and node runs them for
// real (tests/js/live_aboard_pieces.mjs).
//
// A piece (house3d_store.py, contracts §2) stands on a floor at x_m, y_m in
// fabric metres (y runs DOWN the plan, as drawn), z_m is its bottom above
// that floor, and rotation is degrees clockwise on the plan as drawn: 0 faces
// down the plan (+y), 90 faces left (-x). Its recipe's width runs across it,
// its depth from back to front.
//
// The walls here are the 3D view's own wall pieces (live_aboard_house.js
// deriveWalls, with the 3D file's doors and windows cut in), each with the
// parts it is drawn as (wallElements): {x0, y0, x1, y1, thick, kind, els:
// [{z0, z1, glass, leaf}]}. A door's leaf swings open, so it is no wall; a
// window's glass is.

export const PIECE_ID = /^fur_[0-9a-f]{8}$/;
export const ORIGINS = ["build", "photo", "library", "import"];
export const TURN_STEP = 15;               // Turn ⟲ / ⟳
export const SNAP_M = 0.25;                // a wall this near takes a dragged piece's back
export const CLEAR_M = 0.5;                // kept free before a wardrobe's doors, beside a bed
export const HEAD_END_M = 0.6;             // a bed's sides start this far from its head (bedside tables go there)
export const FLAT_M = 0.05;                // a piece this thin (a rug) overlaps nothing
export const TOL_M = 0.01;                 // touching is not overlapping
export const SIZE_MIN_M = 0.001, SIZE_MAX_M = 8, Z_MAX_M = 20;   // the server's ranges (house3d_store.py)
export const Z_STEP_M = 0.01;
const FRONT_KIND = /wardrobe|dresser|cabinet|drawer|armoire|chest/i;
const BED_KIND = /bed|crib|cot/i;

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const mm = (v) => Math.round(v * 1000) / 1000;
const copy = (x) => JSON.parse(JSON.stringify(x));

/** A fresh id for a piece: "fur_" and 8 hex digits. */
export function newPieceId(rand){
  const r = typeof rand === "function" ? rand
    : (globalThis.crypto && globalThis.crypto.getRandomValues
      ? () => globalThis.crypto.getRandomValues(new Uint8Array(1))[0] / 256 : Math.random);
  let hex = "";
  for (let i = 0; i < 8; i++) hex += Math.floor(r() * 16).toString(16);
  return `fur_${hex}`;
}

// ── turning ──────────────────────────────────────────────────────────────────
/** Degrees in [0, 360), to the thousandth (as the server keeps it). */
export function normRot(deg){
  const d = num(deg) ?? 0;
  const r = mm(((d % 360) + 360) % 360);
  return r >= 360 ? 0 : r + 0;
}
/** Turned one step clockwise (dir 1) or anticlockwise (-1), onto the next
 *  multiple of 15° that way (a piece turned to a slanted wall comes back
 *  onto the steps). */
export function turned(rot, dir){
  const r = normRot(rot), s = dir < 0 ? -1 : 1, k = r / TURN_STEP;
  const onStep = Math.abs(k - Math.round(k)) < 1e-6;
  const next = onStep ? Math.round(k) + s : (s > 0 ? Math.ceil(k) : Math.floor(k));
  return normRot(next * TURN_STEP);
}
/** Which way the front faces on the plan, and the way across it (its width). */
export const frontOf = (rot) => { const t = normRot(rot) * Math.PI / 180; return [-Math.sin(t), Math.cos(t)]; };
export const acrossOf = (rot) => { const t = normRot(rot) * Math.PI / 180; return [Math.cos(t), Math.sin(t)]; };
/** The rotation whose front faces plan direction (fx, fy). */
export const rotFacing = (fx, fy) => normRot(Math.atan2(-fx, fy) * 180 / Math.PI);
/** The 3D view's yaw for a rotation (three.js turns anticlockwise seen from
 *  above; the plan's y runs down). */
export const yawOfRot = (rot) => -normRot(rot) * Math.PI / 180;

// ── where someone sits ──────────────────────────────────────────────────────
// A sofa, a chair or a bench is somewhere a person drawn in the house can sit
// (the people the view draws): a sofa a place a seat across its width (its seats,
// or one each SEAT_W_M), a chair or a bench one each SEAT_W_M (at least one),
// each a little ahead of the middle, as high as the kind's seat is
// (SEAT_H: a share of its height, no higher than its max; a stool or a bench
// its own top), facing its front.
export const SEAT_KINDS = Object.freeze({ sofa: { share: 0.55, max: 0.48, ahead: 0.12 }, chair: { share: 0.52, max: 0.5, ahead: 0.05 },
                                          bench: { share: 1, max: 0.6, ahead: 0 } });
export const SEAT_W_M = 0.65;
/** [{key, x, y (plan metres), z (the seat's height over its floor), fx, fy (its front)}] for the pieces on floor fid
 *  (canon(floor_id) === fid). Pure. */
export function seatSpots(pieces, fid, canon = (f) => String(f)){
  const out = [];
  for (const p of Object.values(pieces || {})) {
    const r = p && p.recipe, K = r && SEAT_KINDS[r.kind];
    if (!K || canon(p.floor_id || "main") !== String(fid)) continue;
    const z = sizeOf(r), par = r.params || {}, stool = r.kind === "chair" && par.style === "stool";
    const seatH = mm((num(p.z_m) ?? 0) + (stool ? z.h : Math.min(K.max, z.h * K.share)));
    const n = Math.max(1, r.kind === "sofa" && Number.isInteger(par.seats) ? par.seats : Math.floor(z.w / SEAT_W_M + 0.25));
    const f = frontOf(p.rotation), u = acrossOf(p.rotation), cx = num(p.x_m) ?? 0, cy = num(p.y_m) ?? 0;
    for (let i = 0; i < n; i++) {
      const off = (i - (n - 1) / 2) * (z.w / n), ah = z.d * K.ahead;
      out.push({ key: `${p.id || ""}:${i}`, x: mm(cx + u[0] * off + f[0] * ah), y: mm(cy + u[1] * off + f[1] * ah), z: seatH, fx: f[0], fy: f[1] });
    }
  }
  return out;
}

// ── size and height ─────────────────────────────────────────────────────────
/** A recipe's width, depth and height, kept in the server's range. */
export function sizeOf(recipe){
  const r = recipe && typeof recipe === "object" ? recipe : {};
  const one = (v, d) => clamp(num(v) ?? d, SIZE_MIN_M, SIZE_MAX_M);
  return { w: one(r.width_m, 0.5), d: one(r.depth_m, 0.5), h: one(r.height_m, 0.5) };
}
/** The highest a piece's bottom may go in a room `ceil` metres tall, so its
 *  top stays under the ceiling (0 when it is taller than the room). */
export const zMax = (ceil, h) => mm(Math.max(0, Math.min(Z_MAX_M, (num(ceil) ?? 2.65) - (num(h) ?? 0))));
export const clampZ = (z, ceil, h) => mm(clamp(num(z) ?? 0, 0, zMax(ceil, h)));

// ── floors ───────────────────────────────────────────────────────────────────
/** The floor above (dir 1) or below (-1) floor `fid`: the nearest by height
 *  among floors higher (lower) than it, an indoor one before an outdoor one
 *  at the same height. Indoor floors on one storey (Main and Garage) come
 *  first, in list order, so each is reached. null at the top (bottom), or
 *  for a floor not there. */
export function floorStep(floors, fid, dir){
  const list = (floors || []).filter(f => f && f.id !== undefined && num(f.elev) !== null);
  const cur = list.find(f => String(f.id) === String(fid));
  if (!cur) return null;
  const s = dir < 0 ? -1 : 1;
  if (!cur.outdoor) {
    const same = list.filter(f => !f.outdoor && Math.abs(f.elev - cur.elev) <= 1e-3), i = same.indexOf(cur) + s;
    if (i >= 0 && i < same.length) return String(same[i].id);
  }
  const cands = list.filter(f => s * (f.elev - cur.elev) > 1e-3)
    .sort((a, b) => Math.abs(a.elev - cur.elev) - Math.abs(b.elev - cur.elev) || Number(!!a.outdoor) - Number(!!b.outdoor));
  return cands.length ? String(cands[0].id) : null;
}

// ── the footprint ────────────────────────────────────────────────────────────
// A sectional sofa (2026-11-30; the builders' sectionalOf, the same rule
// here, as this file imports nothing): an L with a return down its left
// (l_left, the −u side) or its right (l_right), or a U with both. Its
// width × depth is the whole footprint; the main run along the back is
// run_d_m deep, each return return_w_m wide and as long as the depth. One
// with no room for that (under SECTIONAL_MIN_M of seat left between the
// returns, or of return in front of the run) is a rectangle, as it is drawn.
const SECTIONAL_MIN_M = 0.2;
const SECTIONAL_SIDES = { l_left: [-1], l_right: [1], u: [-1, 1] };
/** {sides, rd, rw} for a sectional sofa's recipe (its params read as the
 *  builders clamp them) in a w × d box, or null for anything else. */
function sectionalOf(recipe, s){
  const r = recipe && typeof recipe === "object" ? recipe : {};
  if (typeof r.kind !== "string" || r.kind.trim().toLowerCase() !== "sofa" || !r.params || typeof r.params !== "object") return null;
  const k = typeof r.params.sectional === "string" ? r.params.sectional.trim().toLowerCase() : null;
  const sides = k && Object.prototype.hasOwnProperty.call(SECTIONAL_SIDES, k) ? SECTIONAL_SIDES[k] : null;
  const read = (v) => { const n = typeof v === "string" && v.trim() !== "" ? Number(v) : num(v); return Number.isFinite(n) ? clamp(n, 0.6, 1.2) : 0.9; };
  const rd = read(r.params.run_d_m), rw = read(r.params.return_w_m);
  if (!sides || s.d - rd < SECTIONAL_MIN_M - 1e-9 || s.w - sides.length * rw < SECTIONAL_MIN_M - 1e-9) return null;
  return { sides, rd, rw };
}
/** A piece's footprint on the plan: centre, its two axes, half its width and
 *  depth (the box round it), and for a sectional sofa its shape (sectionalOf;
 *  partsOf makes its parts from it). */
export function boxOf(p, size){
  const s = size || sizeOf(p && p.recipe), shape = sectionalOf(p && p.recipe, s);
  return { c: [num(p && p.x_m) ?? 0, num(p && p.y_m) ?? 0], u: acrossOf(p && p.rotation), v: frontOf(p && p.rotation),
           hu: s.w / 2, hv: s.d / 2, z0: num(p && p.z_m) ?? 0, z1: (num(p && p.z_m) ?? 0) + s.h, ...(shape ? { shape } : {}) };
}
/** Its four corners: back left, back right, front right, front left. */
export function cornersOf(b){
  const at = (a, c) => [b.c[0] + b.u[0] * a + b.v[0] * c, b.c[1] + b.u[1] * a + b.v[1] * c];
  return [at(-b.hu, -b.hv), at(b.hu, -b.hv), at(b.hu, b.hv), at(-b.hu, b.hv)];
}
/** The rectangles a box is made of: itself, or a sectional's main run and its
 *  returns (each a box in the same frame, touching, none overlapping). */
export function partsOf(b){
  if (!b.shape) return [b];
  const { sides, rd, rw } = b.shape, at = (a, c) => [b.c[0] + b.u[0] * a + b.v[0] * c, b.c[1] + b.u[1] * a + b.v[1] * c];
  const part = (a, c, hu, hv) => ({ c: at(a, c), u: b.u, v: b.v, hu, hv, z0: b.z0, z1: b.z1 });
  const rest = 2 * b.hv - rd;
  return [part(0, -b.hv + rd / 2, b.hu, rd / 2), ...sides.map(s => part(s * (b.hu - rw / 2), -b.hv + rd + rest / 2, rw / 2, rest / 2))];
}
/** A piece's footprint as a polygon in plan metres: a rectangle's four
 *  corners (cornersOf: back left, back right, front right, front left); a
 *  sectional sofa's L (6 corners) or U (8), from its back left round the same
 *  way. What the flat Map draws, and what the fit checks hold a piece to. */
export function outlineOf(p){
  const b = boxOf(p);
  if (!b.shape) return cornersOf(b);
  const { sides, rd, rw } = b.shape, at = (a, c) => [b.c[0] + b.u[0] * a + b.v[0] * c, b.c[1] + b.u[1] * a + b.v[1] * c];
  const hu = b.hu, hv = b.hv, zr = -hv + rd, pts = [[-hu, -hv], [hu, -hv]];
  if (sides.includes(1)) pts.push([hu, hv], [hu - rw, hv], [hu - rw, zr]); else pts.push([hu, zr]);
  if (sides.includes(-1)) pts.push([-hu + rw, zr], [-hu + rw, hv], [-hu, hv]); else pts.push([-hu, zr]);
  return pts.map(([a, c]) => at(a, c));
}
/** Do two footprints overlap by more than `tol`: any part of one with any of the other. */
function partsOverlap(a, b, tol = TOL_M){
  const pa = partsOf(a), pb = partsOf(b);
  return pa.some(x => pb.some(y => boxesOverlap(x, y, tol)));
}
/** A wall piece as a box on the plan (its centre line, half its thickness). */
function wallBox(w){
  const dx = w.x1 - w.x0, dy = w.y1 - w.y0, len = Math.hypot(dx, dy) || 1e-9;
  return { c: [(w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2], u: [dx / len, dy / len], v: [-dy / len, dx / len],
           hu: len / 2, hv: (num(w.thick) ?? 0.1) / 2, len };
}
/** Do two boxes on the plan overlap by more than `tol` (separating axes)? */
export function boxesOverlap(a, b, tol = TOL_M){
  const d = [b.c[0] - a.c[0], b.c[1] - a.c[1]];
  const dot = (p, q) => p[0] * q[0] + p[1] * q[1];
  for (const ax of [a.u, a.v, b.u, b.v]) {
    const ra = a.hu * Math.abs(dot(a.u, ax)) + a.hv * Math.abs(dot(a.v, ax));
    const rb = b.hu * Math.abs(dot(b.u, ax)) + b.hv * Math.abs(dot(b.v, ax));
    if (Math.abs(dot(d, ax)) >= ra + rb - tol) return false;
  }
  return true;
}
const spansOverlap = (a0, a1, b0, b1, tol = TOL_M) => Math.min(a1, b1) - Math.max(a0, b0) > tol;
/** Is plan point q inside box b (shrunk by tol)? */
function inBox(b, q, tol = TOL_M){
  const d = [q[0] - b.c[0], q[1] - b.c[1]];
  return Math.abs(d[0] * b.u[0] + d[1] * b.u[1]) < b.hu - tol && Math.abs(d[0] * b.v[0] + d[1] * b.v[1]) < b.hv - tol;
}
const isFlat = (b) => b.z1 - b.z0 <= FLAT_M + 1e-9;
/** The solid parts of a wall piece (a door's leaf opens: not solid). */
const solidParts = (w) => (w.els || []).filter(e => !(e.leaf && !e.glass));

// ── a window's sill ─────────────────────────────────────────────────────────
// "Taller than the window's sill" is one rule, read by the fit check, by
// snapping and by a room set's rows: a piece's top, except a sink's or a
// basin's, whose box goes up to its tap. There it is the worktop (the rim):
// the tap stands in front of the glass, as a real one does (2026-11-18).
const WINDOW_ZONE_M = 0.35;                // a window's sill counts for what stands this near in front of it
/** How high piece p reaches where a window's sill is concerned: its top, or
 *  a sink's worktop or a basin's rim (the builders' worktopOf). B: the
 *  builders (live_aboard_furniture.js), or null (then its top). */
export function sillTop(p, size, B){
  const b = boxOf(p, size), w = B && typeof B.worktopOf === "function" ? num(B.worktopOf(p && p.recipe)) : null;
  return w === null ? b.z1 : Math.min(b.z1, b.z0 + w);
}
/** The plan box before a window piece's glass where its sill counts. */
function windowZone(w){
  const wb = wallBox(w);
  return { ...wb, hv: wb.hv + WINDOW_ZONE_M };
}
/** Does box b, reaching up to `top` (sillTop), stand before a window with
 *  its sill lower than that? */
function overSill(b, top, walls){
  for (const w of walls || []) {
    if (w.kind !== "window") continue;
    const pane = (w.els || []).find(e => e.glass);
    if (!pane || !(top > pane.z0 + TOL_M && b.z0 < pane.z1)) continue;
    if (partsOverlap(b, windowZone(w))) return true;
  }
  return false;
}

// ── placing ──────────────────────────────────────────────────────────────────
function inPoly(x, y, P){
  let c = false;
  for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
    const [xi, yi] = P[i], [xj, yj] = P[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c;
  }
  return c;
}
function segFoot(x, y, a, b){
  const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
  const t = L2 ? clamp(((x - a[0]) * dx + (y - a[1]) * dy) / L2, 0, 1) : 0;
  const fx = a[0] + dx * t, fy = a[1] + dy * t;
  return { d: Math.hypot(x - fx, y - fy), fx, fy, ux: dx / (Math.sqrt(L2) || 1), uy: dy / (Math.sqrt(L2) || 1) };
}
/** Where a new piece goes on a floor whose rooms are `rooms` ({pts, spot:
 *  {x, y}, outdoor}), with the view centred on (x, y): there when that is
 *  in a room, else at the nearest indoor room's name spot. It faces into
 *  the room: away from the room's nearest wall. {x, y, rotation, room}. */
export function spotFor(rooms, x, y){
  const list = (rooms || []).filter(r => r && Array.isArray(r.pts) && r.pts.length >= 3);
  const indoor = list.filter(r => !r.outdoor);
  let room = indoor.find(r => inPoly(x, y, r.pts)) || list.find(r => inPoly(x, y, r.pts)) || null;
  let at = [x, y];
  if (!room) {
    const pool = indoor.length ? indoor : list;
    let best = Infinity;
    for (const r of pool) {
      const s = r.spot || { x: r.pts[0][0], y: r.pts[0][1] };
      const dd = Math.hypot(s.x - x, s.y - y);
      if (dd < best) { best = dd; room = r; at = [s.x, s.y]; }
    }
  }
  if (!room) return { x: mm(x), y: mm(y), rotation: 0, room: null };
  // The nearest edge, and its normal into the room.
  let near = null;
  for (let i = 0; i < room.pts.length; i++) {
    const f = segFoot(at[0], at[1], room.pts[i], room.pts[(i + 1) % room.pts.length]);
    if (!near || f.d < near.d) near = f;
  }
  let n = [-near.uy, near.ux];
  if (!inPoly(near.fx + n[0] * 0.05, near.fy + n[1] * 0.05, room.pts)) n = [-n[0], -n[1]];
  return { x: mm(at[0]), y: mm(at[1]), rotation: rotFacing(n[0], n[1]), room };
}
/** A new piece of `recipe` on floor `floorId` at a spot (spotFor). */
export function makePiece(recipe, floorId, spot, origin = "build", rand){
  return { id: newPieceId(rand), recipe: copy(recipe), origin: ORIGINS.includes(origin) ? origin : "build", label: "",
           library_id: null, submission_id: null, floor_id: String(floorId), x_m: mm(num(spot && spot.x) ?? 0),
           y_m: mm(num(spot && spot.y) ?? 0), z_m: 0, rotation: normRot(spot && spot.rotation), entity_id: null, entity_reg_id: null };
}
/** A copy beside the piece: a new id, a little along and down the plan,
 *  bound to no device and shared nowhere (it is not the shared one). */
export function duplicateOf(p, rand){
  const out = copy(p);
  out.id = newPieceId(rand);
  out.x_m = mm((num(p.x_m) ?? 0) + 0.3); out.y_m = mm((num(p.y_m) ?? 0) + 0.3);
  out.entity_id = null; out.entity_reg_id = null; out.submission_id = null;
  delete out.updated_at;
  delete out.plan_ai; delete out.plan_ai_pending;     // a copy didn't come from the plan, and only its original is kept through the Plans tool
  delete out.scan_guess;                              // nor from a scan's guess: it is the owner's own
  return out;
}

// ── snapping to walls ───────────────────────────────────────────────────────
/** Held within SNAP_M of a wall, at any angle, a dragged piece goes back
 *  flush against it, turned to face away from it: only a wall that is solid
 *  for the piece's whole height there (a low sofa under a window's sill
 *  snaps, a sink up to its worktop: sillTop; nothing snaps into a doorway).
 *  B: the builders, or null. {x_m, y_m, rotation, wall} or null. */
export function snapToWall(p, size, walls, reach = SNAP_M, B = null){
  const b = boxOf(p, size), top = sillTop(p, size, B);
  let best = null;
  for (let i = 0; i < (walls || []).length; i++) {
    const w = walls[i], wb = wallBox(w);
    if (!(wb.len > 0.2)) continue;
    const solid = solidParts(w).filter(e => !e.glass);
    if (!solid.some(e => e.z0 <= b.z0 + TOL_M && e.z1 >= top - TOL_M)) continue;
    const d = [b.c[0] - wb.c[0], b.c[1] - wb.c[1]];
    const along = d[0] * wb.u[0] + d[1] * wb.u[1], off = d[0] * wb.v[0] + d[1] * wb.v[1];
    if (Math.abs(along) > wb.hu) continue;                       // its centre beside the wall's length
    const side = off >= 0 ? 1 : -1, gap = Math.abs(off) - wb.hv - b.hv;
    if (gap > reach || gap < -b.hv - wb.hv) continue;
    if (!best || Math.abs(gap) < Math.abs(best.gap)) best = { i, wb, side, along, gap };
  }
  if (!best) return null;
  const { wb, side, along } = best, n = [wb.v[0] * side, wb.v[1] * side], o = wb.hv + b.hv;
  return { x_m: mm(wb.c[0] + wb.u[0] * along + n[0] * o), y_m: mm(wb.c[1] + wb.u[1] * along + n[1] * o),
           rotation: rotFacing(n[0], n[1]), wall: best.i };
}

// ── placing exactly ─────────────────────────────────────────────────────────
export const NUDGE_M = [0.01, 0.1];        // an arrow key moves a piece 1 cm, with Shift 10 cm
export const FINE_TURN = 1;                // [ and ] with Shift turn it 1° (without, onto the next 15°)
export const GAP_REACH_M = 8;              // the walls measured to while placing are this near at most
export const HANG_REACH_M = 8;             // Hang on wall: the nearest wall, this near at most (across a big room)
export const HANG_MID_M = 1.4;             // Hang on wall: its middle this high, unless it is raised already
export const COORD_MAX_M = 10000;          // the server's range for x and y (house3d_store.py)

/** Turned `deg` degrees clockwise, any angle. */
export const turnedBy = (rot, deg) => normRot((num(rot) ?? 0) + (num(deg) ?? 0));
/** An arrow key's step on the plan (m) as the view is seen: `right` is the
 *  plan direction of the screen's right ([x, y], y down the plan), snapped
 *  to the nearest plan axis, so Right moves it right on the screen and Up
 *  away. Not an arrow: null. */
export function arrowStep(key, right, m){
  const r = Array.isArray(right) && (num(right[0]) || num(right[1])) ? right : [1, 0];
  const [rx, ry] = Math.abs(r[0]) >= Math.abs(r[1]) ? [Math.sign(r[0]), 0] : [0, Math.sign(r[1])];
  const up = [ry, -rx], s = num(m) ?? NUDGE_M[0];
  const dir = { ArrowRight: [rx, ry], ArrowLeft: [-rx, -ry], ArrowUp: up, ArrowDown: [-up[0], -up[1]] }[key];
  return dir ? [mm(dir[0] * s) + 0, mm(dir[1] * s) + 0] : null;
}
/** Where a ray from plan point o along unit d first meets box b, as a
 *  distance along it (0 from inside), or null. */
function rayBox(o, d, b){
  const q = [o[0] - b.c[0], o[1] - b.c[1]], lo = [q[0] * b.u[0] + q[1] * b.u[1], q[0] * b.v[0] + q[1] * b.v[1]];
  const ld = [d[0] * b.u[0] + d[1] * b.u[1], d[0] * b.v[0] + d[1] * b.v[1]], h = [b.hu, b.hv];
  let t0 = -Infinity, t1 = Infinity;
  for (let i = 0; i < 2; i++) {
    if (Math.abs(ld[i]) < 1e-12) { if (Math.abs(lo[i]) > h[i]) return null; continue; }
    const a = (-h[i] - lo[i]) / ld[i], c = (h[i] - lo[i]) / ld[i];
    t0 = Math.max(t0, Math.min(a, c)); t1 = Math.min(t1, Math.max(a, c));
  }
  return t1 >= Math.max(t0, 0) ? Math.max(t0, 0) : null;
}
/** How far the piece stands from the walls: from the middle of each side of
 *  its footprint straight out to the first wall (its face, a door or a
 *  window in it too), the nearer on each of its two axes. [{side ("back" |
 *  "front" | "left" | "right"), d (m), from: [x, y], to: [x, y]}], up to
 *  two, none further than `reach`. */
export function wallGaps(p, size, walls, reach = GAP_REACH_M){
  const b = boxOf(p, size), boxes = (walls || []).map(wallBox).filter(w => w.len > 0.05), out = [];
  for (const pair of [[["back", b.v, -1, b.hv], ["front", b.v, 1, b.hv]], [["left", b.u, -1, b.hu], ["right", b.u, 1, b.hu]]]) {
    let best = null;
    for (const [side, ax, s, half] of pair) {
      const dir = [ax[0] * s, ax[1] * s], from = [b.c[0] + dir[0] * half, b.c[1] + dir[1] * half];
      let t = null;
      for (const w of boxes) { const h = rayBox(from, dir, w); if (h !== null && (t === null || h < t)) t = h; }
      if (t === null || t > reach) continue;
      if (!best || t < best.d) best = { side, d: mm(t), from: [mm(from[0]), mm(from[1])], to: [mm(from[0] + dir[0] * t), mm(from[1] + dir[1] * t)] };
    }
    if (best) out.push(best);
  }
  return out;
}
/** Stand on what's under it: the top of the highest piece its middle is
 *  over that stands no higher than it does (a lamp onto the table it is
 *  over, a TV onto its unit); nothing under it, the floor. {z_m, on (that
 *  piece's id, or null)}. */
export function standOn(p, others){
  const b = boxOf(p);
  let best = null;
  for (const o of others || []) {
    if (!o || o.id === p.id) continue;
    const ob = boxOf(o);
    if (ob.z0 > b.z0 + TOL_M || !partsOf(ob).some(q => inBox(q, b.c, 0))) continue;
    if (!best || ob.z1 > best.z) best = { z: ob.z1, on: o.id };
  }
  return best ? { z_m: mm(best.z), on: best.on } : { z_m: 0, on: null };
}
/** Hang on wall: its middle `mid` metres above the floor (kept under the
 *  ceiling `ceil`), its back flush against the nearest wall that is solid
 *  there (within HANG_REACH_M, its middle beside that wall's length; a sink
 *  or a basin up to its worktop or rim, as snapping: sillTop), facing away
 *  from it. B: the builders, or null. {x_m, y_m, z_m, rotation, wall} or null. */
export function hangOnWall(p, size, walls, mid = HANG_MID_M, ceil, B = null){
  const s = size || sizeOf(p && p.recipe);
  const z = clampZ((num(mid) ?? HANG_MID_M) - s.h / 2, ceil, s.h);
  const at = snapToWall({ ...p, z_m: z }, s, walls, HANG_REACH_M, B);
  return at ? { ...at, z_m: z } : null;
}

// ── fit checks: warnings, never blocks ───────────────────────────────────────
/** The doors among a floor's wall pieces, as the quarter circle each sweeps
 *  (the editor draws the same arcs): swingOf(pc) is the view's own
 *  HOUSE.openingSwing for it ({hinge: "a" | "b", side}). A door over 1.8 m
 *  is a garage's, which rolls up. */
export function doorSwings(walls, swingOf){
  const out = [];
  for (const w of walls || []) {
    if (w.kind !== "door") continue;
    const len = Math.hypot(w.x1 - w.x0, w.y1 - w.y0);
    if (len < 0.3 || len > 1.8) continue;
    const sw = swingOf(w) || { hinge: "a", side: 1 }, hb = sw.hinge === "b";
    const hx = hb ? w.x1 : w.x0, hy = hb ? w.y1 : w.y0;
    const leaf = (w.els || []).find(e => e.leaf && !e.glass);
    out.push({ hx, hy, ux: ((hb ? w.x0 : w.x1) - hx) / len, uy: ((hb ? w.y0 : w.y1) - hy) / len,
               sx: w.nx * sw.side, sy: w.ny * sw.side, r: len, head: leaf ? leaf.z1 : 2.03 });
  }
  return out;
}
const WAY_M = 0.9;                         // an opening's way reaches out this far each side, at most
/** The way through each door and doorway (an opening with no door has no
 *  swing to keep clear, 2026-11-19): its width, out on both sides as far as
 *  it is wide (as far as a door that wide swings; WAY_M at most), up to its
 *  head. A room set keeps out of it. [{zone, head}] */
function openingWays(walls){
  const out = [];
  for (const w of walls || []) {
    if (w.kind !== "door" && w.kind !== "doorway") continue;
    const parts = solidParts(w), wb = wallBox(w);
    if (parts.some(e => e.z0 <= TOL_M && e.z1 >= 1)) continue;          // walled up here (a split level's gap under this floor)
    out.push({ zone: { ...wb, hv: wb.hv + Math.min(wb.len, WAY_M) }, head: Math.min(Infinity, ...parts.filter(e => e.z0 > TOL_M).map(e => e.z0)) });
  }
  return out;
}
function inSwing(dr, q){
  const d = [q[0] - dr.hx, q[1] - dr.hy];
  return Math.hypot(d[0], d[1]) < dr.r - TOL_M && d[0] * dr.ux + d[1] * dr.uy > TOL_M && d[0] * dr.sx + d[1] * dr.sy > TOL_M;
}
function swingHits(dr, b){
  if (b.shape) return partsOf(b).some(q => swingHits(dr, q));
  const pts = cornersOf(b);
  for (let i = 0; i < 4; i++) { const a = pts[i], c = pts[(i + 1) % 4]; pts.push([(a[0] + c[0]) / 2, (a[1] + c[1]) / 2]); }
  pts.push(b.c);
  if (pts.some(q => inSwing(dr, q))) return true;
  const arc = [[dr.hx, dr.hy]];
  for (let k = 0; k <= 8; k++) {
    const t = k / 8 * Math.PI / 2, cx = Math.cos(t), sx = Math.sin(t);
    for (const f of [0.5, 0.97]) arc.push([dr.hx + (dr.ux * cx + dr.sx * sx) * dr.r * f, dr.hy + (dr.uy * cx + dr.sy * sx) * dr.r * f]);
  }
  return arc.some(q => inBox(b, q));
}
/** Where a piece must leave room: before a wardrobe's or a dresser's front,
 *  beside a bed (from its foot to HEAD_END_M short of its head). */
function clearZones(p, b){
  const kind = String((p.recipe && p.recipe.kind) || "");
  if (FRONT_KIND.test(kind)) {
    return [{ c: [b.c[0] + b.v[0] * (b.hv + CLEAR_M / 2), b.c[1] + b.v[1] * (b.hv + CLEAR_M / 2)], u: b.u, v: b.v, hu: b.hu, hv: CLEAR_M / 2, what: "front" }];
  }
  if (BED_KIND.test(kind)) {
    const len = Math.max(0.2, 2 * b.hv - HEAD_END_M), mid = b.hv - len / 2;   // towards the foot (the front)
    return [-1, 1].map(s => ({ c: [b.c[0] + b.u[0] * s * (b.hu + CLEAR_M / 2) + b.v[0] * mid, b.c[1] + b.u[1] * s * (b.hu + CLEAR_M / 2) + b.v[1] * mid],
                               u: b.u, v: b.v, hu: CLEAR_M / 2, hv: len / 2, what: "side" }));
  }
  return [];
}
/** What is wrong with where piece `p` stands, as a list of
 *  {kind, with?}: "wall" (into a wall), "overlap" (another piece, its box
 *  in 3D, height and all), "door" (in a door's swing), "blocks" (before a
 *  wardrobe's or dresser's front, or a bed's side: `with` is that piece,
 *  `what` "front" or "side"), "blocked" (the same, the other way round),
 *  "window" (taller than a window's sill, in front of it: sillTop). scene = {walls,
 *  doors: [{hx, hy, ux, uy, sx, sy, r, head}] (hinge, along the shut door,
 *  towards the side it opens, its width), others: [pieces on the same floor],
 *  B: the builders (or none)}. */
export function fitChecks(p, scene){
  const out = [], b = boxOf(p), sc = scene || {};
  if (isFlat(b)) return out;                                   // a rug lies under things
  for (const w of sc.walls || []) {
    const wb = wallBox(w);
    if (!partsOverlap(b, wb)) continue;
    if (solidParts(w).some(e => spansOverlap(b.z0, b.z1, e.z0, e.z1))) { out.push({ kind: "wall" }); break; }
  }
  for (const o of sc.others || []) {
    if (!o || o.id === p.id) continue;
    const ob = boxOf(o);
    if (isFlat(ob)) continue;
    if (partsOverlap(b, ob) && spansOverlap(b.z0, b.z1, ob.z0, ob.z1)) out.push({ kind: "overlap", with: o.id });
    for (const z of clearZones(o, ob)) {
      if (partsOverlap(b, z) && spansOverlap(b.z0, b.z1, ob.z0, ob.z1)) { out.push({ kind: "blocks", with: o.id, what: z.what }); break; }
    }
    for (const z of clearZones(p, b)) {
      if (partsOverlap(ob, z) && spansOverlap(ob.z0, ob.z1, b.z0, b.z1)) { out.push({ kind: "blocked", with: o.id, what: z.what }); break; }
    }
  }
  for (const dr of sc.doors || []) {
    if (b.z0 < (num(dr.head) ?? 2.03) && swingHits(dr, b)) { out.push({ kind: "door" }); break; }
  }
  if (overSill(b, sillTop(p, null, sc.B), sc.walls)) out.push({ kind: "window" });
  return out;
}

// ── stairs from a plan ──────────────────────────────────────────────────────
// A first guess, never placed silently: what a stair room (an area named
// Stairs, Stairwell, Staircase…) would hold, and any piece squared to the
// walls of the room it stands in. "Upstairs" and "downstairs" are not stair
// rooms (the word has to stand alone).
/** A step past the top of a flight, on the plan: [x, y], or null. `rise` is
 *  its climb (STOREY.stairReach), B the stairs builder (live_aboard_furniture.js). */
export function stairExitPoint(p, rise, B){
  if (!B || typeof B.stairFlights !== "function" || !p || !p.recipe) return null;
  const S = sizeOf(p.recipe), L0 = B.stairFlights({ w: S.w, d: S.d, h: rise }, p.recipe.params || {});
  if (!L0 || !L0.exit) return null;
  const u = acrossOf(p.rotation), v = frontOf(p.rotation), lx = L0.exit.x + L0.exit.dx * 0.3, lz = L0.exit.z + L0.exit.dz * 0.3;
  return [(num(p.x_m) ?? 0) + u[0] * lx + v[0] * lz, (num(p.y_m) ?? 0) + u[1] * lx + v[1] * lz];
}
/** How a flight comes out (Furnish's warnings and the opt-in report, one
 *  rule): "ok" (its top lands in a room on the level it reaches), "landing"
 *  (in no room there), "nofloor" (nothing above to reach), or null (not
 *  stairs, or no floor of its own). floors: [{elev, outdoor, rooms: [{pts, outdoor}]}]. */
export function stairOutcome(p, reach, floors, B, inPoly){
  if (!reach || !reach.from) return null;
  if (!reach.to) return "nofloor";
  const pt = stairExitPoint(p, reach.rise, B);
  if (!pt) return null;
  const up = (floors || []).filter(f => f && !f.outdoor && Math.abs(f.elev - reach.to.elev) <= 1e-3);
  return up.some(f => (f.rooms || []).some(rm => rm && !rm.outdoor && Array.isArray(rm.pts) && rm.pts.length >= 3 && inPoly(pt[0], pt[1], rm.pts)))
    ? "ok" : "landing";
}
export const STAIR_ROOM = /(^|[^a-z])(stairs?|stair ?case|stair ?way|stair ?well|escaliers?|treppe(nhaus)?|escaleras?|scal[ae]|trap(pen)?(huis|hal)?)([^a-z]|$)/i;
export const SQUARE_TOL_DEG = 12;           // a piece this near a wall's direction is squared to it
const TREAD_M = 0.26;                       // a comfortable going, for sizing a guess
/** `rot` turned onto the nearest direction of a room's walls (theirs or at
 *  right angles to them), when it is within `tol` degrees of one; else as it
 *  is. Long walls count first: a short jog in a wall doesn't decide. */
export function squareRot(rot, pts, tol = SQUARE_TOL_DEG){
  const r0 = normRot(rot);
  let best = null;
  for (let i = 0; i < (pts || []).length; i++) {
    const a = pts[i], b = pts[(i + 1) % pts.length], len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!(len > 0.4)) continue;
    const th = Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI;
    const dlt = ((((r0 - th) % 90) + 135) % 90) - 45;           // −45 … 45
    if (Math.abs(dlt) <= tol && (!best || len > best.len)) best = { dlt, len };
  }
  return best ? normRot(r0 - best.dlt) : r0;
}
/** The flight a stair room would hold, going up `rise` metres: squared to
 *  its longest wall, a straight one against a long wall when the room is
 *  long enough, else a U or a flight round two landings filling it; no rail
 *  until one is chosen. {params, width_m, depth_m, x_m, y_m, rotation}. */
export function stairForRoom(room, rise){
  const pts = room && Array.isArray(room.pts) ? room.pts : [];
  if (pts.length < 3) return null;
  let e = null;
  for (let i = 0; i < pts.length; i++) {
    const a = pts[i], b = pts[(i + 1) % pts.length], len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!e || len > e.len) e = { len, u: [(b[0] - a[0]) / (len || 1), (b[1] - a[1]) / (len || 1)] };
  }
  const u = e.u, v = [-u[1], u[0]];
  const us = pts.map(p => p[0] * u[0] + p[1] * u[1]), vs = pts.map(p => p[0] * v[0] + p[1] * v[1]);
  const u0 = Math.min(...us), u1 = Math.max(...us), v0 = Math.min(...vs), v1 = Math.max(...vs);
  let Lu = u1 - u0, Lv = v1 - v0, ax = u, nx = v, a0 = u0, b0 = v0;
  if (Lv > Lu) { [Lu, Lv] = [Lv, Lu]; ax = v; nx = [-u[0], -u[1]]; a0 = v0; b0 = -u1; }   // run along the long side
  const R = Math.max(0.3, num(rise) ?? 2.8), N = Math.max(2, Math.ceil(R / 0.19 - 1e-9)), need = (N - 1) * TREAD_M;
  const gap = 0.03, w = clamp(Lv - 2 * gap, 0.7, 1.0);
  const at = (al, ac) => [ax[0] * al + nx[0] * ac, ax[1] * al + nx[1] * ac];
  // Climbing toward +ax: the front (the bottom step) faces −ax.
  const rotation = rotFacing(-ax[0], -ax[1]);
  let params, W, D, c;
  if (Lu - 2 * gap >= need * 0.85 || Lv < 1.8) {
    D = clamp(Math.min(need, Lu - 2 * gap), 0.6, 8); W = w;
    // Against the room's wall on its −nx side.
    c = at(a0 + gap + D / 2, b0 + gap + W / 2);
    params = { shape: "straight", style: "closed", rail: "none" };
  } else {
    W = clamp(Lv - 2 * gap, 1.8, 4); D = clamp(Lu - 2 * gap, 1.8, 8);
    const f = Math.min(W / 2, D / 2), uFits = 2 * (D - f) >= need * 0.85;
    params = { shape: uFits ? "u" : "l2", style: "closed", rail: "none", turn: "left" };
    c = at(a0 + gap + D / 2, b0 + gap + W / 2);
  }
  return { params, width_m: mm(W), depth_m: mm(D), x_m: mm(c[0]), y_m: mm(c[1]), rotation };
}

// ── room sets (2026-11) ─────────────────────────────────────────────────────
// A set (the builders' ROOM_SETS: a kitchen along one wall or round a corner,
// a bathroom, a bedroom, a living room, a dining room, an office) laid out in
// one room as a first go to drag and change. Its rows run along the room's
// walls ("back", the wall tried as the back; "front" across from it; "left"
// and "right", from the back corner out), each piece's back flush against a
// wall that is solid for its whole height there (snapToWall), so a row steps
// past doorways, past windows too low for it (overSill, the fit check's own
// rule: a sink fits under a sill as high as its worktop), and past whatever
// already stands there. A kitchen's sink, a bathroom's basin, goes under a
// window its row passes (2026-11-18, 2026-11-19). In a room of odd shape a
// wall of the frame need not be one of the room's: a row that finds no room
// there tries the room's other wall runs, whole (2026-11-19). An
// L-kitchen's run closes up to the corner (its fill). Its free pieces stand
// about the room (fractions of it) or by a piece of the set (a coffee table
// before the sofa, chairs round the table, a lamp on a bedside table). Every
// piece lies wholly inside the room, none overlaps another (a rug lies under
// things), none is in a door's swing or the way through a door or a doorway
// (openingWays); a piece with nowhere to go is left out. Each of the room's
// walls is tried as the back, the longest first; the one that seats the most
// wins (a big piece, a bed or a table, counting for more than a small one).
//
// set = {rows: [{wall, from ("start" | "center" | "end"), z?, fill?: {r, min,
// max} (a row from its end: the unit it closes up to its start with, its
// narrowest and widest), items}], free:
// [{r, key?, at?: [along, out] (0…1 of the room), rel?: key, off?: [across,
// front] (m, in that piece's own frame), face?: "front" | "back" | "left" |
// "right" | "anchor" | "same" | "away", on?: true}]}; a row's item is {r:
// recipe, key?, alt?: [recipes tried after it]}. pts: the room's outline;
// walls: the floor's wall pieces; opts: {others: pieces already on the
// floor, doors: doorSwings, B: the builders (sillTop)}. → {pieces: [{recipe,
// x_m, y_m, z_m, rotation, key}], left_out}.
export const SET_STEP_M = 0.05;            // a row looks for room in steps this long
const SET_REACH_M = 0.4;                   // a row piece's back finds its wall this near
const MOVED_SCORE = 0.75;                  // a row moved to another wall run counts for this much of one on its own wall
/** Is box b wholly inside outline pts (its corners and the middles of its
 *  sides, 1 cm in: a piece flush on the outline's own line is in)? */
function inRoom(b, pts){
  if (b.shape) return partsOf(b).every(q => inRoom(q, pts));
  const c = cornersOf(b), q = [...c];
  for (let i = 0; i < 4; i++) q.push([(c[i][0] + c[(i + 1) % 4][0]) / 2, (c[i][1] + c[(i + 1) % 4][1]) / 2]);
  return q.every(([x, y]) => {
    const dx = b.c[0] - x, dy = b.c[1] - y, l = Math.hypot(dx, dy) || 1;
    return inPoly(x + dx / l * 0.01, y + dy / l * 0.01, pts);
  });
}
const setCount = (rows, free) => rows.reduce((k, r) => k + ((r && r.items) || []).length, 0) + free.length;
export function layoutSet(set, pts, walls, opts = {}){
  const P = (pts || []).filter(q => Array.isArray(q) && num(q[0]) !== null && num(q[1]) !== null);
  const rows = Array.isArray(set && set.rows) ? set.rows : [], free = Array.isArray(set && set.free) ? set.free : [];
  if (P.length < 3) return { pieces: [], left_out: setCount(rows, free) };
  const others = ((opts && opts.others) || []).filter(o => o && o.recipe).map(o => boxOf(o));
  const doors = (opts && opts.doors) || [], W = (walls || []).filter(w => wallBox(w).len > 0.2), B = (opts && opts.B) || null;
  // The outline's edges, each with its normal into the room, the longest first.
  const edges = [];
  for (let i = 0; i < P.length; i++) {
    const a = P[i], b = P[(i + 1) % P.length], len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (len < 0.6) continue;
    const u = [(b[0] - a[0]) / len, (b[1] - a[1]) / len], m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    let n = [-u[1], u[0]];
    if (!inPoly(m[0] + n[0] * 0.05, m[1] + n[1] * 0.05, P)) n = [-n[0], -n[1]];
    edges.push({ a, u, n, len });
  }
  edges.sort((p, q) => q.len - p.len);
  const ways = openingWays(W), runs = edges.map(e => ({ o: e.a, dir: e.u, face: e.n, len: e.len }));
  let best = null;
  for (const e of edges.slice(0, 8)) {
    const got = layoutFrame(e, P, W, others, doors, rows, free, B, ways, runs);
    if (!best || got.score > best.score) best = got;
  }
  if (!best) return { pieces: [], left_out: setCount(rows, free) };
  return { pieces: best.placed.map(q => ({ recipe: copy(q.recipe), x_m: mm(q.b.c[0]), y_m: mm(q.b.c[1]), z_m: mm(q.b.z0), rotation: q.rot,
                                           key: q.key || null })),
           left_out: best.left };
}
/** One go at a set with edge e as the back wall: {placed, score, left}.
 *  ways: openingWays; runs: the room's wall runs (its outline's edges) as lines. */
function layoutFrame(e, P, walls, others, doors, rows, free, B, ways, runs){
  const { a, u, n } = e;
  const S = P.map(q => (q[0] - a[0]) * u[0] + (q[1] - a[1]) * u[1]), T = P.map(q => (q[0] - a[0]) * n[0] + (q[1] - a[1]) * n[1]);
  const s0 = Math.min(...S), s1 = Math.max(...S), t0 = Math.min(0, ...T), t1 = Math.max(...T);
  const at = (s, t) => [a[0] + u[0] * s + n[0] * t, a[1] + u[1] * s + n[1] * t];
  const placed = [];
  let score = 0, left = 0;
  // Each wall of the frame: where its line starts, which way it runs, which way its pieces face.
  const lines = {
    back:  { o: at(0, 0), dir: u, face: n, len: e.len },
    front: { o: at(s0, t1), dir: u, face: [-n[0], -n[1]], len: s1 - s0 },
    left:  { o: at(s0, t0), dir: n, face: u, len: t1 - t0 },
    right: { o: at(s1, t0), dir: n, face: [-u[0], -u[1]], len: t1 - t0 },
  };
  // The house's own wall pieces along a frame's wall (none drawn: a piece
  // stands a typical half wall in from the outline). A row's piece snaps to
  // these alone, so one in a corner is never taken by the wall across it.
  const wallsAlong = (L) => walls.filter(w => {
    const wb = wallBox(w), cr = Math.abs(wb.u[0] * L.dir[1] - wb.u[1] * L.dir[0]);
    const d = Math.abs((wb.c[0] - L.o[0]) * L.face[0] + (wb.c[1] - L.o[1]) * L.face[1]);
    return cr < 0.05 && d < 0.3;
  });
  const solid = walls.map(w => ({ wb: wallBox(w), parts: solidParts(w) }));
  // top: a row's piece, as high as a window's sill sees it (sillTop).
  const fits = (b, skip = null, top = null) => {
    if (!inRoom(b, P)) return false;
    if (isFlat(b)) return true;                               // a rug lies under things
    if (solid.some(({ wb, parts }) => partsOverlap(b, wb) && parts.some(el => spansOverlap(b.z0, b.z1, el.z0, el.z1)))) return false;
    for (const o of [...others, ...placed.map(q => q.b)]) {
      if (o === skip || isFlat(o)) continue;
      if (partsOverlap(b, o) && spansOverlap(b.z0, b.z1, o.z0, o.z1)) return false;
    }
    if (top !== null && overSill(b, top, walls)) return false;
    if (ways.some(o => b.z0 < o.head && partsOverlap(b, o.zone))) return false;
    return !doors.some(dr => b.z0 < (num(dr.head) ?? 2.03) && swingHits(dr, b));
  };
  const boxAt = (recipe, c, rot, z) => boxOf({ recipe, x_m: c[0], y_m: c[1], z_m: z, rotation: rot });
  const keep = (recipe, b, rot, key) => { placed.push({ recipe, b, rot, key }); score += 1 + 4 * b.hu * b.hv; };
  // Piece r of a row along line R (own: the wall pieces along it, wallsAlong),
  // `pos` along it, `z` up: its box where it fits, its back flush on the wall
  // there (only on a wall solid for its whole height), else null.
  const rowBox = (R, own, r, pos, z, skip = null) => {
    const s = sizeOf(r), rot = rotFacing(R.face[0], R.face[1]), along = pos + s.w / 2, out = s.d / 2 + 0.05;
    let c = [R.o[0] + R.dir[0] * along + R.face[0] * out, R.o[1] + R.dir[1] * along + R.face[1] * out];
    if (own.length) {
      const sn = snapToWall({ recipe: r, x_m: c[0], y_m: c[1], z_m: z, rotation: rot }, s, own, SET_REACH_M, B);
      if (!sn || Math.abs(((sn.rotation - rot + 540) % 360) - 180) > 1) return null;
      c = [sn.x_m, sn.y_m];
    }
    const b = boxAt(r, c, rot, z);
    return fits(b, skip, sillTop({ recipe: r, z_m: z }, s, B)) ? b : null;
  };
  const dot = (p, q) => p[0] * q[0] + p[1] * q[1];
  const sameLine = (R, L) => Math.abs(R.dir[0] * L.dir[1] - R.dir[1] * L.dir[0]) < 0.05 && dot(R.face, L.face) > 0.95
    && Math.abs(dot([R.o[0] - L.o[0], R.o[1] - L.o[1]], L.face)) < 0.05;
  // A piece measured to its worktop at a window (a sink, a basin: sillTop, the builders' worktopOf).
  const wet = (r) => !!r && sillTop({ recipe: r }, null, B) < sizeOf(r).h - TOL_M;
  // ── the rows ──
  const settled = new Set(["back"]), laid = [];
  for (const row of rows) {
    if (!row) continue;
    let L = lines[row.wall] || lines.back;
    const items = Array.isArray(row.items) ? row.items : [], z = Math.max(0, num(row.z) ?? 0);
    const total = items.reduce((sum, it) => sum + sizeOf(it && it.r).w, 0);
    const from = row.from === "end" ? "end" : row.from === "center" ? "center" : "start";
    const n0 = placed.length, s0 = score, l0 = left;
    // The row's pieces in the order seq, from its start (or end) along line R.
    const lay = (seq, R) => {
      const own = wallsAlong(R), rot = rotFacing(R.face[0], R.face[1]);
      const order = from === "end" ? seq.map((_, i) => seq.length - 1 - i) : seq.map((_, i) => i);
      let cur = from === "end" ? R.len : from === "center" ? Math.max(0, (R.len - total) / 2) : 0;
      for (const i of order) {
        const it = seq[i];
        let done = false;
        for (const r of it && it.r ? [it.r, ...(Array.isArray(it.alt) ? it.alt : [])] : []) {
          const s = sizeOf(r);
          for (let k = 0; k < 400 && !done; k++) {
            const pos = from === "end" ? cur - s.w - k * SET_STEP_M : cur + k * SET_STEP_M;
            if (pos < -1e-6 || pos + s.w > R.len + 1e-6) break;
            const b = rowBox(R, own, r, pos, z);
            if (!b) continue;
            keep(r, b, rot, it.key);
            cur = from === "end" ? pos : pos + s.w;
            done = true;
          }
          if (done) break;
        }
        if (!done) left++;
      }
    };
    lay(items, L);
    // In a room of odd shape (2026-11-19) a wall of the frame (front, left,
    // right) need not be one of the room's: a row that finds no room at all
    // there (an L-shaped bedroom's wardrobe, its dresser) is laid, whole,
    // along each of the room's other wall runs (those facing its way first,
    // the longest first) and goes where most of it fits. The rows after it
    // on that wall follow it (an L-kitchen's wall cabinets). A row that fits
    // in part stays: a kitchen's run is shortened, not moved. Moved, it
    // counts for less (MOVED_SCORE): a frame whose rows stand where the set
    // means them (a sofa across from the TV) wins over one that moves them.
    let moved = false;
    if (!settled.has(row.wall) && left > l0 && placed.length === n0) {
      let got = { L, placed: placed.slice(n0), score, left };
      const tries = runs.filter(R => !sameLine(R, L)).sort((p, q) => dot(q.face, L.face) - dot(p.face, L.face) || q.len - p.len);
      for (const R of tries) {
        placed.length = n0; score = s0; left = l0;
        lay(items, R);
        if (score > got.score + 1e-9) got = { L: R, placed: placed.slice(n0), score, left };
      }
      placed.length = n0; placed.push(...got.placed); score = got.score; left = got.left;
      moved = got.L !== L; L = got.L;
      if (lines[row.wall]) lines[row.wall] = L;
    }
    settled.add(row.wall);
    // A kitchen's sink, a bathroom's basin, under a window (2026-11-18,
    // 2026-11-19): when this row passes under a window, the sink moves along
    // the row to where it stands most nearly under its middle, the others
    // keeping their order. The row starts where it did and every piece must
    // still find its room, else it stays as it was.
    const si = items.findIndex(it => it && wet(it.r));
    const panes = si < 0 ? [] : walls.filter(w => w.kind === "window" && (w.els || []).some(el => el.glass))
      .map(w => ({ wb: wallBox(w), zone: windowZone(w) })).filter(pn => Math.abs(pn.wb.u[0] * L.dir[1] - pn.wb.u[1] * L.dir[0]) < 0.05);
    // How far a piece's middle is from the middle of the window it stands under (its middle within the window), or null.
    const offWindow = (q) => panes.reduce((d, pn) => {
      const o = Math.abs((q.b.c[0] - pn.wb.c[0]) * pn.wb.u[0] + (q.b.c[1] - pn.wb.c[1]) * pn.wb.u[1]);
      return boxesOverlap(q.b, pn.zone) && o <= pn.wb.hu && (d === null || o < d) ? o : d;
    }, null);
    const mine = placed.slice(n0), sink = mine.find(q => wet(q.recipe));
    const kindsOf = (qs) => qs.map(q => q.recipe.kind).sort().join();
    if (sink && mine.some(q => panes.some(pn => boxesOverlap(q.b, pn.zone)))) {
      const was = { d: offWindow(sink), placed: mine, score, left };
      let best = was;
      // The nearest places first: of two as good, the sink moves least.
      const js = items.map((_, j) => j).filter(j => j !== si).sort((j1, j2) => Math.abs(j1 - si) - Math.abs(j2 - si) || j1 - j2);
      for (const j of js) {
        const seq = items.filter((_, i) => i !== si);
        seq.splice(j, 0, items[si]);
        placed.length = n0; score = s0; left = l0;
        lay(seq, L);
        // The same pieces placed (none lost for it), the sink nearer the middle of a window.
        const got = placed.slice(n0), s2 = got.find(q => wet(q.recipe)), d = s2 ? offWindow(s2) : null;
        if (d !== null && kindsOf(got) === kindsOf(mine) && (best.d === null || d < best.d - 1e-6)) best = { d, placed: got, score, left };
      }
      placed.length = n0; placed.push(...best.placed); score = best.score; left = best.left;
    }
    if (moved) score = s0 + (score - s0) * MOVED_SCORE;
    laid.push({ row, L, mine: placed.slice(n0) });
  }
  // ── closing a run (2026-11-19) ──
  // A row laid from its end with a fill (an L-kitchen's run along the back
  // wall) runs on toward its start up to what stands there (the other run's
  // corner unit) or the end of the wall: units of the fill, none wider than
  // it, the last as wide as what is left, so the worktop runs into the
  // corner. A gap narrower than the narrowest unit widens the run's end unit
  // when that is of the fill's kind. They are not the set's own pieces: they
  // count for no frame.
  for (const { row, L, mine } of laid) {
    const f = row.fill, min = num(f && f.min) ?? 0, max = num(f && f.max) ?? 0;
    if (!f || !f.r || row.from !== "end" || !mine.length || !(min > 0)) continue;
    const z = Math.max(0, num(row.z) ?? 0), own = wallsAlong(L), rot = rotFacing(L.face[0], L.face[1]);
    const lo = (q) => dot([q.b.c[0] - L.o[0], q.b.c[1] - L.o[1]], L.dir) - q.b.hu;   // where a piece of it starts along L
    const end = mine.reduce((q0, q) => (lo(q) < lo(q0) ? q : q0)), to = mm(lo(end)), unit = (w) => ({ ...f.r, width_m: mm(w) });
    // How much wall is free before it: the widest unit that fits there, to the
    // centimetre; stopped by a piece (not the wall's end), a centimetre short
    // of touching it.
    let room = 0;
    while (room + 0.01 <= to + 1e-6 && rowBox(L, own, unit(room + 0.01), to - room - 0.01, z)) room = mm(room + 0.01);
    if (room + 0.01 <= to + 1e-6) room = mm(Math.max(0, room - TOL_M));
    if (room >= min - 1e-6) {
      for (let at0 = to, rest = room; rest >= min - 1e-6;) {
        const w = mm(rest - sizeOf(f.r).w < min - 1e-6 ? Math.min(rest, max) : sizeOf(f.r).w), r = unit(w), b = rowBox(L, own, r, mm(at0 - w), z);
        if (!b) break;
        placed.push({ recipe: r, b, rot, key: null });
        at0 = mm(at0 - w); rest = mm(rest - w);
      }
    } else if (room > 0 && end.recipe.kind === f.r.kind && sizeOf(end.recipe).w + room <= max + 1e-6) {
      const r = { ...end.recipe, width_m: mm(sizeOf(end.recipe).w + room) }, b = rowBox(L, own, r, to - room, z, end.b);
      if (b) { end.recipe = r; end.b = b; }
    }
  }
  // ── the free pieces ──
  const m = at((s0 + s1) / 2, (t0 + t1) / 2);
  for (const f of free) {
    const anchor = f && f.rel ? placed.find(q => q.key === f.rel) : null;
    if (!f || !f.r || (f.rel && !anchor)) { left++; continue; }
    let c, rot, z = 0, skip = null;
    if (anchor) {
      const au = acrossOf(anchor.rot), av = frontOf(anchor.rot), o = Array.isArray(f.off) ? f.off : [0, 0];
      const ox = num(o[0]) ?? 0, oy = num(o[1]) ?? 0;
      c = [anchor.b.c[0] + au[0] * ox + av[0] * oy, anchor.b.c[1] + au[1] * ox + av[1] * oy];
      rot = f.face === "anchor" ? rotFacing(anchor.b.c[0] - c[0], anchor.b.c[1] - c[1]) : f.face === "away" ? normRot(anchor.rot + 180) : anchor.rot;
      if (f.on) { z = anchor.b.z1; skip = anchor.b; }
    } else {
      const fr = Array.isArray(f.at) ? f.at : [0.5, 0.5];
      c = at(s0 + (s1 - s0) * clamp(num(fr[0]) ?? 0.5, 0, 1), t0 + (t1 - t0) * clamp(num(fr[1]) ?? 0.5, 0, 1));
      const fc = { front: n, back: [-n[0], -n[1]], left: u, right: [-u[0], -u[1]] }[f.face] || n;
      rot = rotFacing(fc[0], fc[1]);
    }
    // Where it was meant to go; else, by a piece of the set, a little toward
    // the room's middle (on a piece: there or not at all); else, about the
    // room, the nearest spot it fits (an L-shaped room's middle is no room).
    const tries = [];
    for (let k = 0; k <= (f.on ? 0 : 6); k++) tries.push([c[0] + (m[0] - c[0]) * k * 0.08, c[1] + (m[1] - c[1]) * k * 0.08]);
    if (!anchor) {
      const step = Math.max(0.1, Math.sqrt((s1 - s0) * (t1 - t0) / 2500)), grid = [];
      for (let ss = s0; ss <= s1; ss += step) for (let tt = t0; tt <= t1; tt += step) grid.push(at(ss, tt));
      grid.sort((p, q) => Math.hypot(p[0] - c[0], p[1] - c[1]) - Math.hypot(q[0] - c[0], q[1] - c[1]));
      tries.push(...grid);
    }
    const spot = tries.map(q => boxAt(f.r, q, rot, z)).find(b => fits(b, skip));
    if (spot) keep(f.r, spot, rot, f.key); else left++;
  }
  return { placed, score, left };
}
