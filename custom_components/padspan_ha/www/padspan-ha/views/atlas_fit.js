// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// How big the house is drawn on a screen, as one rule and one measure.
//
// THE RULE (2026-11-19, after the wall opened "very small, with tons of space
// around it" for the sixth time): on a screen that shows the whole house, the
// floors are arranged FOR THAT SCREEN'S SHAPE so the house is drawn as large
// as it can be with every room in sight. The spacing is worked out here from
// the screen, never read from a saved number.
//
// Why every earlier fix came undone: the two numbers that decide the size
// (how far apart the floors stand, and how far each is set sideways) were ONE
// saved setting shared by every screen and by two views, the Overview tab's
// small map and the Atlas. Saved for one, they were wrong for all the others:
// a spacing that suits a narrow column stacks the floors into a tall, thin
// tower on a wide wall, which then has to shrink to fit its height. Tuning the
// number fixed whichever screen was being looked at and broke the rest.
//
// THE MEASURE: shortfall() compares the size the house IS drawn at with the
// size this screen allows. The wall checks it after every drawing
// (lights_map.js) and moves in if it is far back; tests hold it for sample
// houses on every screen shape (tests/js/atlas_fit.mjs), so a change that
// brings the far-back view home again fails before it ships.
//
// Pure: no DOM, no settings. The geometry comes from iso_lights.fabricFrame at
// spacing 0, where a floor's place is base + storey * (sideways, -spacing).

/** Drawing units around the house inside its box: room strokes, floor badges and marker halos reach a little past a room's own corners. */
export const PAD = { x: 30, top: 50, bottom: 70 };
/** The spacings a layout may use, in drawing units. Below 60 the plates' own thickness (18) and the floor badges crowd; past 420 nothing is gained on any screen. */
export const SPACING = { min: 60, max: 420, step: 10 };
export const SIDEWAYS = { max: 520, step: 20 };
/** How much of the rooms below a floor may sit under that floor's plate. A sliver of a far corner reads as depth; more hides rooms. */
export const HIDDEN_MAX = 0.02;
/** And how much of any ONE room: 2% of a whole house can be a third of one deck (seen on the first real wall). */
export const ROOM_HIDDEN_MAX = 0.06;

const inPoly = (x, y, poly) => {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};

/**
 * Each drawn floor at spacing 0: its storey, its rooms' corners and sample
 * points inside them, and its plate (the slab under the rooms, top face and
 * the bottom face 18 units lower), all in drawing units.
 * `frame` is fabricFrame(model, floors, FG, HG) for ANY FG/HG: the storey's
 * own shift is taken back out.
 */
export function floorShapes(frame, FG = 0, HG = 0) {
  const shapes = [];
  if (!frame || !Array.isArray(frame.levels)) return shapes;
  const at = (x, y, z) => { const k = frame.rankOf(z), p = frame.iso(x, y, z); return [p[0] - k * HG, p[1] + k * FG]; };
  let pad = 0;
  const boxes = new Map();
  for (const z of frame.levels) {
    let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity;
    for (const r of frame.rooms) if (r.z === z) for (const p of r.pts) { a = Math.min(a, p[0]); c = Math.max(c, p[0]); b = Math.min(b, p[1]); d = Math.max(d, p[1]); }
    for (const l of frame.lights) if (l.z === z) { a = Math.min(a, l.x); c = Math.max(c, l.x); b = Math.min(b, l.y); d = Math.max(d, l.y); }
    if (Number.isFinite(a)) { boxes.set(z, [a, b, c, d]); pad = Math.max(pad, (c - a) / 2, (d - b) / 2); }
  }
  pad = Math.max(0.4, pad * 0.08);          // iso_lights.buildIsoSVG's slabPad
  for (const z of frame.levels) {
    const box = boxes.get(z);
    if (!box) continue;
    const [a, b, c, d] = [box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad];
    const top = [at(a, b, z), at(c, b, z), at(c, d, z), at(a, d, z)];
    const rooms = [], samples = [], byRoom = [];
    for (const r of frame.rooms) {
      if (r.z !== z || !r.pts || r.pts.length < 3) continue;
      const poly = r.pts.map(p => at(p[0], p[1], z));
      rooms.push(poly);
      const first = samples.length;
      // Sample points inside the room, on a grid in metres (its corners too): what a plate above could hide.
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const p of r.pts) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); }
      const step = Math.max(0.25, Math.max(x1 - x0, y1 - y0) / 8);
      for (let x = x0 + step / 2; x < x1; x += step) for (let y = y0 + step / 2; y < y1; y += step) {
        if (inPoly(x, y, r.pts)) samples.push(at(x, y, z));
      }
      for (const p of poly) samples.push(p);
      byRoom.push([first, samples.length]);       // this room's samples: [from, to)
    }
    shapes.push({ z, k: frame.rankOf(z), rooms, samples, byRoom, plate: top, thick: 18 });
  }
  return shapes;
}

const shift = (p, s, FG, HG) => [p[0] + s.k * HG, p[1] - s.k * FG];

/** The house's box at this spacing: every room corner and plate corner, both faces. {x0,y0,x1,y1} or null with nothing drawn. */
export function houseBox(shapes, FG, HG, only = null) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const grow = (p) => { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); };
  for (const s of shapes) {
    if (only && !only(s.z)) continue;
    for (const p of s.plate) { const q = shift(p, s, FG, HG); grow(q); grow([q[0], q[1] + s.thick]); }
    for (const r of s.rooms) for (const p of r) grow(shift(p, s, FG, HG));
  }
  return Number.isFinite(x0) ? { x0, y0, x1, y1 } : null;
}

/**
 * The box the drawing itself takes at this spacing, before its pads: as wide as the house with its plates, as tall as
 * the ROOMS (iso_lights.buildIsoSVG measures its height from the rooms alone; a plate's corners sit inside the pads).
 * tests/js/atlas_fit.mjs holds this equal to the drawing's own viewBox.
 */
export function drawingBox(shapes, FG, HG) {
  const all = houseBox(shapes, FG, HG);
  if (!all) return null;
  let y0 = Infinity, y1 = -Infinity;
  for (const s of shapes) for (const r of s.rooms) for (const p of r) { const y = p[1] - s.k * FG; y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  return Number.isFinite(y0) ? { x0: all.x0, x1: all.x1, y0, y1 } : all;
}

/**
 * What the higher floors' plates hide at this spacing: {share, worst}. `share` is the part of ALL the rooms' sample
 * points under a plate (0 to 1); `worst` is the same for the one room that loses most.
 */
export function hiddenAt(shapes, FG, HG) {
  let all = 0, hidden = 0, worst = 0;
  for (const low of shapes) {
    const above = shapes.filter(s => s.k > low.k).map(s => {
      const top = s.plate.map(p => shift(p, s, FG, HG));
      // The plate with its thickness: the top face swept 18 units down.
      const ys = top.map(p => p[1]), xs = top.map(p => p[0]);
      const left = top[xs.indexOf(Math.min(...xs))], right = top[xs.indexOf(Math.max(...xs))];
      const high = top[ys.indexOf(Math.min(...ys))], lowp = top[ys.indexOf(Math.max(...ys))];
      return [high, right, [right[0], right[1] + s.thick], [lowp[0], lowp[1] + s.thick], [left[0], left[1] + s.thick], left];
    });
    if (!above.length) { all += low.samples.length; continue; }
    const under = low.samples.map(p => { const q = shift(p, low, FG, HG); return above.some(poly => inPoly(q[0], q[1], poly)); });
    all += under.length;
    for (const u of under) if (u) hidden++;
    for (const [from, to] of low.byRoom || []) {
      let n = 0;
      for (let i = from; i < to; i++) if (under[i]) n++;
      if (to > from) worst = Math.max(worst, n / (to - from));
    }
  }
  return { share: all ? hidden / all : 0, worst };
}
/** The share of the rooms' sample points that sit under a higher floor's plate at this spacing (0 to 1). */
export const hiddenShare = (shapes, FG, HG) => hiddenAt(shapes, FG, HG).share;

/** Screen pixels per drawing unit when a box is shown whole inside a stage ("contain"), with the pads and the key's row. */
export function unitPx(box, stageW, stageH, extra = 0) {
  if (!box || !(stageW > 0) || !(stageH > 0)) return 0;
  const w = box.x1 - box.x0 + 2 * PAD.x, h = box.y1 - box.y0 + PAD.top + PAD.bottom + extra;
  return Math.min(stageW / w, stageH / h);
}

/**
 * The arrangement that draws the whole house largest on a stage of this
 * shape with (nearly) every room in sight: {floorGap, horizGap, px, hidden}.
 * One floor, or nothing drawn: the spacing does not matter, the defaults come
 * back. `extra` is the height the floor key takes under the house, in units.
 *
 * Largest first; then, among the arrangements within 3% of the largest, the
 * one whose box is nearest the stage's own shape, so the room left over is
 * shared out between the floors and not left as an empty band along one
 * edge. A last tie goes to the more upright stack, so the answer never
 * flickers between two equals.
 */
export function bestLayout(shapes, stageW, stageH, { extra = 32, hiddenMax = HIDDEN_MAX, roomHiddenMax = ROOM_HIDDEN_MAX } = {}) {
  const fallback = { floorGap: 150, horizGap: 0, px: unitPx(drawingBox(shapes || [], 150, 0), stageW, stageH, extra), hidden: 0 };
  if (!shapes || shapes.length < 2 || !(stageW > 0) || !(stageH > 0)) return fallback;
  const seen = [];
  let top = 0;
  for (let FG = SPACING.min; FG <= SPACING.max; FG += SPACING.step) {
    for (let HG = -SIDEWAYS.max; HG <= SIDEWAYS.max; HG += SIDEWAYS.step) {
      const box = drawingBox(shapes, FG, HG), px = unitPx(box, stageW, stageH, extra);
      if (px < top * 0.97) continue;                       // cannot be chosen: skip the costlier check
      const hid = hiddenAt(shapes, FG, HG), hidden = hid.share;
      if (hidden > hiddenMax || hid.worst > roomHiddenMax) continue;
      const w = (box.x1 - box.x0 + 2 * PAD.x) * px, h = (box.y1 - box.y0 + PAD.top + PAD.bottom + extra) * px;
      seen.push({ floorGap: FG, horizGap: HG, px, hidden, used: (w * h) / (stageW * stageH) });
      if (px > top) top = px;
    }
  }
  let best = null;
  for (const c of seen) {
    if (c.px < top * 0.97) continue;
    if (!best || c.used > best.used + 0.004
        || (Math.abs(c.used - best.used) <= 0.004 && Math.abs(c.horizGap) < Math.abs(best.horizGap))) best = c;
  }
  return best ? { floorGap: best.floorGap, horizGap: best.horizGap, px: best.px, hidden: best.hidden } : fallback;
}

/**
 * The spacing nearest `from` (a saved one) at which the higher floors hide no more of the rooms below than a layout
 * may (HIDDEN_MAX of them all, ROOM_HIDDEN_MAX of any one room), the floors set `HG` sideways and stacked straight up,
 * never sideways: `from` itself when it is clear, else the clear spacing nearest it, above or below (the larger of two
 * as near); when none is clear, the one that hides least (of all the rooms, then of the worst room), the nearest
 * `from` of those. A clear answer is inside the limits `from` is past; with none clear, `from` is weighed with the
 * rest, so the answer never hides more than `from` does. Nearest, as the house then looks most as it was set up; the
 * larger of two as near, as floors further apart read as storeys; the same answer every time for the same house.
 * Both ways, as hiding does not only fall as the spacing grows: floors stacked over one another clear as they move
 * apart, but floors set apart, or beside each other, are clear close and start to cover as they move apart (the
 * Overview's ⟳ 90°: a turn can bring one floor over the rooms of another, at a Gap set for the house unturned).
 */
export function nearestClearSpacing(shapes, HG, { from = SPACING.min, hiddenMax = HIDDEN_MAX, roomHiddenMax = ROOM_HIDDEN_MAX } = {}) {
  const spacings = [from];
  for (let FG = SPACING.min; FG <= SPACING.max; FG += SPACING.step) if (FG !== from) spacings.push(FG);
  spacings.sort((a, b) => (Math.abs(a - from) - Math.abs(b - from)) || (b - a));   // nearest first; the larger of two as near
  let least = null;
  for (const FG of spacings) {
    const hid = hiddenAt(shapes || [], FG, HG);
    if (hid.share <= hiddenMax && hid.worst <= roomHiddenMax) return FG;
    if (!least || hid.share < least.share || (hid.share === least.share && hid.worst < least.worst)) least = { FG, share: hid.share, worst: hid.worst };
  }
  return least.FG;
}

/**
 * How much of a stage a drawn house takes: {w, h, area} as shares (0 to 1).
 * Boxes are {x0,y0,x1,y1} or DOMRect-like {left,top,right,bottom}, in the
 * same units as each other. For saying it; `shortfall` is the judge.
 */
export function fillOf(house, stage) {
  const n = (b) => (b && Number.isFinite(b.x0 ?? b.left)
    ? { x0: b.x0 ?? b.left, y0: b.y0 ?? b.top, x1: b.x1 ?? b.right, y1: b.y1 ?? b.bottom } : null);
  const a = n(house), s = n(stage);
  if (!a || !s || !(s.x1 > s.x0) || !(s.y1 > s.y0)) return { w: 0, h: 0, area: 0, known: false };
  const w = Math.max(0, Math.min(a.x1, s.x1) - Math.max(a.x0, s.x0)) / (s.x1 - s.x0);
  const h = Math.max(0, Math.min(a.y1, s.y1) - Math.max(a.y0, s.y0)) / (s.y1 - s.y0);
  return { w, h, area: w * h, known: true };
}

/** A whole-house view drawn at under this share of the size its screen allows is the far-back view nobody accepts. */
export const FAR_BACK = 0.85;

/**
 * The judge: how the size a house IS drawn at compares with the size this
 * screen allows (both in screen pixels per drawing unit): {ratio, low}.
 * A long low house on a tall screen fills little of it and is still as large
 * as it can be: that is not far back. A house at 70% of what the screen
 * allows is, whatever shares of the screen it happens to cover.
 */
export function shortfall(drawnPx, bestPx) {
  if (!(drawnPx > 0) || !(bestPx > 0)) return { ratio: 0, low: false, known: false };
  const ratio = drawnPx / bestPx;
  return { ratio, low: ratio < FAR_BACK, known: true };
}

/**
 * Edgecut (a screen's ⋯ list, off unless ticked; the owner, 2026-11-24: "Cut the edges left to right. Minimize empty
 * space"; "In the multi floor view, it is assumed the floors at the top and bottom can be cut off"). The zoom at
 * which the rooms cover the whole stage, edge to edge both ways: no empty ground shows beside the house, and the
 * house runs off the screen the other way (a tall stack of floors on a wide wall loses its top and bottom floors'
 * far parts). Boxes {x0,y0,x1,y1} in screen pixels, measured at zoom z0: the rooms' and the stage's. Never below 100%
 * (the whole house), never past EDGE.max; floored to a hundredth, so the same screen gives the same zoom every drawing.
 */
export const EDGE = { max: 4 };
export function edgeZoom(z0, rooms, stage) {
  const w = (b) => b.x1 - b.x0, h = (b) => b.y1 - b.y0;
  if (!(z0 > 0) || !rooms || !stage || !(w(rooms) > 0) || !(h(rooms) > 0) || !(w(stage) > 0) || !(h(stage) > 0)) return 1;
  const kCover = Math.max(w(stage) / w(rooms), h(stage) / h(rooms));
  return Math.max(1, Math.min(EDGE.max, Math.floor(z0 * kCover * 100) / 100));
}

/**
 * A wall's regular view, Edgecut off (the owner, 2026-12-07: "edgecut is for left to right, the regular mode should
 * always have cut the top and bottom floors a bit"). The zoom at which the rooms stand CUT.tall times the stage's
 * height, so a tall stack of floors loses a little of its top and bottom floors and takes back the empty sides; never
 * past the zoom that fills the stage's width (nothing is gained past it, and Edgecut is the one that cuts the sides),
 * never below 100%. Boxes as edgeZoom's; floored to a hundredth, so the same screen gives the same zoom every drawing.
 */
export const CUT = { tall: 1.3 };
export function cutZoom(z0, rooms, stage, tall = CUT.tall) {
  const w = (b) => b.x1 - b.x0, h = (b) => b.y1 - b.y0;
  if (!(z0 > 0) || !rooms || !stage || !(w(rooms) > 0) || !(h(rooms) > 0) || !(w(stage) > 0) || !(h(stage) > 0)) return 1;
  const k = Math.min(w(stage) / w(rooms), tall * h(stage) / h(rooms));
  return Math.max(1, Math.min(EDGE.max, Math.floor(z0 * k * 100) / 100));
}

/**
 * The frame a wall was last zoomed or moved to by hand, as that screen keeps it (lights_map, localStorage): {zoom, fx,
 * fy}, the view's centre as shares of the rooms' box. Anything else, or a number out of range: null (the regular cut).
 */
export function frameOf(raw) {
  let o = null;
  try { o = typeof raw === "string" ? JSON.parse(raw) : raw; } catch (_) { return null; }
  if (!o || typeof o !== "object") return null;
  const zoom = Number(o.zoom), fx = Number(o.fx), fy = Number(o.fy);
  const ok = (v, lo, hi) => Number.isFinite(v) && v >= lo && v <= hi;
  return ok(zoom, 0.4, EDGE.max) && ok(fx, -1, 2) && ok(fy, -1, 2) ? { zoom, fx, fy } : null;
}

/**
 * Puzzle pieces (a screen's ⋯ list, off unless ticked; the owner, 2026-12-07: "takes what you had before you reverted,
 * but to a new level. Use every trick in the book to use up all the screen space", then "allow for some twists and
 * resizes to make this creative ... something magical and different"). Every floor is a piece the shape of its own
 * rooms, with its name on a tab (iso_lights' roomPlates and puzzle tab). Each piece is turned in its own plane (a twist,
 * PUZZLE.twists), sized on its own (PUZZLE.sizes, never more than PUZZLE.spread apart), and slid in from above, below,
 * left or right until it meets the others with a small gap; then each grows into the room left round it, drifting a
 * cell if that lets it grow. Judged by how much of the stage the rooms cover once the whole is fitted to it; among
 * arrangements within PUZZLE.variety, more different twists (a puzzle, not a stack turned), then more floors above the
 * floors under them. No piece ever covers another: every room in sight.
 *
 * Then 2026-12-08: "you need more of an artistic slant here, the straight forward one looks out of place" (a piece
 * twisted 45° from its walls draws as a flat plan seen from straight above among slanted ones). So every piece keeps
 * the isometric's slant (its walls never closer to square on the screen than PUZZLE.slant, slantOf), and every piece
 * leans a few degrees on the screen like a card laid on a table (PUZZLE.tilts, never upright), neighbours leaning
 * different ways where that fits as well.
 *
 * `frameAt(place)` is fabricFrame of the house with that place ({z: [0, 0, twist, 1, tilt]} for every floor); `names`
 * {z: name} sizes the tabs; `keepOut` (a function, asked once the pieces are packed) the screen's own buttons standing
 * over the stage ([[x0, y0, x1, y1], ...] stage pixels): no piece grows or moves under them. Steps (puzzleSteps) yield between arrangements so a screen can work it out in slices
 * (puzzleLayoutAsync); puzzleLayout runs them at once. {place: {z: [dx, dy, twist, size, tilt]}, px, cover} or null.
 */
export const PAD_PUZZLE = { x: 30, top: 12, bottom: 26 };
export const PUZZLE = { cell: 10, gap: 22, beam: 4, twists: Array.from({ length: 12 }, (_, i) => -75 + i * 15),
  coarse: [-60, -30, 0, 30, 60, 90], sizes: [0.9, 1, 1.12, 1.25, 1.4], spread: 1.6, rounds: 2, variety: 0.04, tab: { h: 30, lift: 6 },
  slant: 75, tilts: [-9, -5, 5, 9], square: 10, squareMax: 0.12 };
/** How slanted a piece looks: the angle (degrees) its two runs of walls make on the screen once its walls run `deg`
 *  degrees in plan (wallRun plus its twist). 60 is the isometric's own; 90 a flat plan seen from straight above. */
export function slantOf(deg) {
  const e = (deg * Math.PI) / 180, c = Math.cos(e), s = Math.sin(e);
  const a = [0.866 * (c - s), 0.5 * (c + s)], b = [0.866 * (-s - c), 0.5 * (c - s)];
  const k = Math.abs(a[0] * b[0] + a[1] * b[1]) / (Math.hypot(a[0], a[1]) * Math.hypot(b[0], b[1]));
  return (Math.acos(Math.min(1, k)) * 180) / Math.PI;
}
/** The share of some outlines' length (screen) that runs within PUZZLE.square degrees of level or upright: a piece
 *  drawn mostly square to the screen reads as a plan seen from straight above, not a slanted piece. */
export function squareShare(polys, within = PUZZLE.square) {
  let all = 0, sq = 0;
  for (const p of polys || []) for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length], len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!(len > 0)) continue;
    const t = ((((Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI) % 90) + 90) % 90;
    all += len; if (Math.min(t, 90 - t) < within) sq += len;
  }
  return all ? sq / all : 0;
}
/** The way most of some rooms' walls run in plan (degrees, 0 up to 90): their edges, the longer counting more. */
export function wallRun(polys) {
  let c = 0, s = 0;
  for (const p of polys || []) for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length], dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy);
    if (!(len > 0)) continue;
    const t = 4 * Math.atan2(dy, dx); c += len * Math.cos(t); s += len * Math.sin(t);
  }
  if (!c && !s) return 0;
  const d = (Math.atan2(s, c) * 180) / Math.PI / 4;
  return ((d % 90) + 90) % 90;
}
/** The tab a piece's name sits on, its knob on the piece's topmost corner (the leftmost of a level top): [x0, y0, x1, y1]
 *  in drawing units (iso_lights draws it here). A slanted or leaning piece's box corner is often nowhere near it. */
export function pieceTab(polys, name) {
  let x0 = Infinity, y0 = Infinity;
  for (const p of polys) for (const q of p) if (q[1] < y0 - 0.5 || (Math.abs(q[1] - y0) <= 0.5 && q[0] < x0)) { x0 = q[0]; y0 = Math.min(y0, q[1]); }
  if (!Number.isFinite(x0)) return null;
  const w = 46 + String(name || "").length * 8.2;
  return [x0, y0 - PUZZLE.tab.h - PUZZLE.tab.lift, x0 + w, y0 - PUZZLE.tab.lift];
}
/** A tab leaning with its piece (`lean` degrees on the screen, about its knob on the piece's corner): the box round it. */
export function tabBox(tab, lean = 0) {
  if (!tab || !lean) return tab;
  const [x0, y0, x1, y1] = tab, ky = y1 + PUZZLE.tab.lift, a = (lean * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a);
  const q = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(([x, y]) => [x0 + (x - x0) * c - (y - ky) * s, ky + (x - x0) * s + (y - ky) * c]);
  return [Math.min(...q.map(v => v[0])), Math.min(...q.map(v => v[1])), Math.max(...q.map(v => v[0])), Math.max(...q.map(v => v[1]))];
}
const polyArea = (p) => { let a = 0; for (let i = 0, j = p.length - 1; i < p.length; j = i++) a += (p[j][0] + p[i][0]) * (p[j][1] - p[i][1]); return Math.abs(a) / 2; };
const NONE = 0x3fffffff, BASE = 2000, SPAN = 4000;
// A piece's reach in each column and row of cells: its rooms, their edge 18 units deep and its tab, half the gap round.
function profileOf(z, k, polys, thick, tab, cell, gap, area = 0) {
  const cols = new Map(), rows = new Map();
  const put = (x, y) => {
    const a = Math.floor(x / cell), b = Math.floor(y / cell);
    const c = cols.get(a); if (!c) cols.set(a, [b, b]); else { if (b < c[0]) c[0] = b; if (b > c[1]) c[1] = b; }
    const r = rows.get(b); if (!r) rows.set(b, [a, a]); else { if (a < r[0]) r[0] = a; if (a > r[1]) r[1] = a; }
  };
  const step = cell / 3;
  const edge = (x1, y1, x2, y2, deep) => {
    const n = Math.max(1, Math.ceil(Math.hypot(x2 - x1, y2 - y1) / step));
    for (let j = 0; j <= n; j++) { const x = x1 + ((x2 - x1) * j) / n, y = y1 + ((y2 - y1) * j) / n; for (let t = 0; t < deep; t += step) put(x, y + t); put(x, y + deep); }
  };
  for (const poly of polys) for (let i = 0; i < poly.length; i++) { const p = poly[i], q = poly[(i + 1) % poly.length]; edge(p[0], p[1], q[0], q[1], thick); }
  if (tab) { for (let y = tab[1]; y <= tab[3]; y += step) { put(tab[0], y); put(tab[2], y); } edge(tab[0], tab[1], tab[2], tab[1], 0); edge(tab[0], tab[3], tab[2], tab[3], 0); }
  if (!cols.size) return null;
  const d = Math.ceil(gap / 2 / cell);
  const grow = (m) => { const out = new Map(); for (const [i, [lo, hi]] of m) for (let k2 = i - d; k2 <= i + d; k2++) { const o = out.get(k2); if (!o) out.set(k2, [lo - d, hi + d]); else { o[0] = Math.min(o[0], lo - d); o[1] = Math.max(o[1], hi + d); } } return out; };
  const C = grow(cols), R = grow(rows), as = [...C.keys()], bs = [...R.keys()];
  return { z, k, area, cols: C, rows: R, minA: Math.min(...as), maxA: Math.max(...as), minB: Math.min(...bs), maxB: Math.max(...bs) };
}
// The cells a piece covers (rooms filled, their edge, its tab), half the gap round: for growing pieces into the room left.
function cellsOf(polys, thick, tab, cell, d, m, n) {
  const out = new Set(), deep = Math.ceil(thick / cell), key = (a, b) => (a + BASE) * SPAN + (b + BASE);
  const fill = (a, b) => { for (let i = a - d; i <= a + d; i++) for (let j = b - d; j <= b + d + deep; j++) out.add(key(i + m, j + n)); };
  for (const poly of polys) {
    let y0 = Infinity, y1 = -Infinity;
    for (const q of poly) { y0 = Math.min(y0, q[1]); y1 = Math.max(y1, q[1]); }
    for (let b = Math.floor(y0 / cell); b <= Math.floor(y1 / cell); b++) {
      const y = (b + 0.5) * cell, xs = [];
      for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) { const [xi, yi] = poly[i], [xj, yj] = poly[j]; if ((yi > y) !== (yj > y)) xs.push(xi + ((y - yi) * (xj - xi)) / (yj - yi)); }
      xs.sort((u, v) => u - v);
      for (let t = 0; t + 1 < xs.length; t += 2) for (let a = Math.floor(xs[t] / cell); a <= Math.floor(xs[t + 1] / cell); a++) fill(a, b);
    }
    for (const q of poly) fill(Math.floor(q[0] / cell), Math.floor(q[1] / cell));
  }
  if (tab) for (let a = Math.floor(tab[0] / cell); a <= Math.floor(tab[2] / cell); a++) for (let b = Math.floor(tab[1] / cell); b <= Math.floor(tab[3] / cell); b++) fill(a, b);
  return out;
}
function unionOf(p) {
  const st = { top: new Int32Array(SPAN).fill(NONE), bot: new Int32Array(SPAN).fill(-NONE), left: new Int32Array(SPAN).fill(NONE),
    right: new Int32Array(SPAN).fill(-NONE), minA: NONE, maxA: -NONE, minB: NONE, maxB: -NONE, placed: [] };
  return addTo(st, p, 0, 0);
}
function addTo(st, p, m, n) {
  for (const [a, [lo, hi]] of p.cols) { const i = a + m + BASE; if (lo + n < st.top[i]) st.top[i] = lo + n; if (hi + n > st.bot[i]) st.bot[i] = hi + n; }
  for (const [b, [lo, hi]] of p.rows) { const i = b + n + BASE; if (lo + m < st.left[i]) st.left[i] = lo + m; if (hi + m > st.right[i]) st.right[i] = hi + m; }
  st.minA = Math.min(st.minA, p.minA + m); st.maxA = Math.max(st.maxA, p.maxA + m);
  st.minB = Math.min(st.minB, p.minB + n); st.maxB = Math.max(st.maxB, p.maxB + n);
  st.placed.push({ z: p.z, k: p.k, m, n, cy: (p.minB + p.maxB) / 2 + n });
  return st;
}
const copyOf = (st) => ({ top: st.top.slice(), bot: st.bot.slice(), left: st.left.slice(), right: st.right.slice(),
  minA: st.minA, maxA: st.maxA, minB: st.minB, maxB: st.maxB, placed: st.placed.map(x => ({ ...x })) });
const pxOf = (w, h, cell, W, H) => Math.min(W / (w * cell + 2 * PAD_PUZZLE.x), H / (h * cell + PAD_PUZZLE.top + PAD_PUZZLE.bottom));
const orderedOf = (placed) => { let n = 0; for (const a of placed) for (const b of placed) if (a.k > b.k && a.cy < b.cy) n++; return n; };
// The pieces slid together, best few kept at each step, every order of the floors (up to four).
function packed(pieces, cell, W, H, beam) {
  const orders = [];
  const perm = (left, got) => { if (!left.length) { orders.push(got); return; } left.forEach((p, i) => perm([...left.slice(0, i), ...left.slice(i + 1)], [...got, p])); };
  if (pieces.length <= 3) perm(pieces, []);
  else if (pieces.length === 4) { const big = [...pieces].sort((a, b) => b.area - a.area)[0]; perm(pieces.filter(p => p !== big), [big]); }
  else orders.push([...pieces].sort((a, b) => b.k - a.k));
  let best = null;
  for (const order of orders) {
    let states = [unionOf(order[0])];
    for (const p of order.slice(1)) {
      const cands = [];
      for (const st of states) {
        const fits = (m, n) => {
          const w = Math.max(st.maxA, p.maxA + m) - Math.min(st.minA, p.minA + m) + 1, h = Math.max(st.maxB, p.maxB + n) - Math.min(st.minB, p.minB + n) + 1;
          cands.push({ st, m, n, px: pxOf(w, h, cell, W, H) });
        };
        for (let m = st.minA - p.maxA; m <= st.maxA - p.minA; m++) {
          let below = -NONE, above = NONE;
          for (const [a, [lo, hi]] of p.cols) { const i = a + m + BASE; if (st.bot[i] === -NONE) continue; below = Math.max(below, st.bot[i] + 1 - lo); above = Math.min(above, st.top[i] - 1 - hi); }
          if (below !== -NONE) { fits(m, below); fits(m, above); }
        }
        for (let n = st.minB - p.maxB; n <= st.maxB - p.minB; n++) {
          let right = -NONE, left = NONE;
          for (const [b, [lo, hi]] of p.rows) { const i = b + n + BASE; if (st.right[i] === -NONE) continue; right = Math.max(right, st.right[i] + 1 - lo); left = Math.min(left, st.left[i] - 1 - hi); }
          if (right !== -NONE) { fits(right, n); fits(left, n); }
        }
      }
      cands.sort((a, b) => b.px - a.px);
      const keep = [], seen = new Set();
      for (const c of cands) {
        const key = `${states.indexOf(c.st)}|${c.m}|${c.n}`;
        if (seen.has(key)) continue;
        seen.add(key); keep.push(addTo(copyOf(c.st), p, c.m, c.n));
        if (keep.length >= beam) break;
      }
      states = keep;
    }
    for (const st of states) {
      const w = st.maxA - st.minA + 1, h = st.maxB - st.minB + 1, px = pxOf(w, h, cell, W, H);
      const cand = { px, w, h, minA: st.minA, minB: st.minB, ordered: orderedOf(st.placed), placed: st.placed };
      if (!best || px > best.px * 1.02 || (px >= best.px * 0.98 && cand.ordered > best.ordered)) best = cand;
    }
  }
  return best;
}
export function* puzzleSteps(frameAt, stageW, stageH, { names = {}, cell = PUZZLE.cell, gap = PUZZLE.gap, beam = PUZZLE.beam,
  twists = PUZZLE.twists, sizes = PUZZLE.sizes, spread = PUZZLE.spread, rounds = PUZZLE.rounds, variety = PUZZLE.variety,
  slant = PUZZLE.slant, tilts = PUZZLE.tilts, keepOut = null } = {}) {
  if (!(stageW > 0) || !(stageH > 0)) return null;
  // The pieces: each island of each floor ("z" for a floor in one piece, "z:i" for its island i; iso_lights islandList),
  // its rooms at each twist (one frame a twist), its area, and its middle (sizes go about it). Island 0 carries the
  // floor's name on its tab; the others a tab with its number only.
  const f0 = frameAt(null), keys = [], meta = new Map();
  for (const z of f0.levels) {
    const isl = typeof f0.islandList === "function" ? f0.islandList(z) : [{ rooms: f0.rooms.filter(r => r.z === z) }];
    isl.forEach((one, i) => {
      const key = isl.length > 1 ? `${z}:${i}` : String(z), run = wallRun((one.rooms || []).filter(r => r.pts && r.pts.length >= 3).map(r => r.pts));
      keys.push(key); meta.set(key, { z, i, k: f0.rankOf(z), name: i === 0 ? names[z] : "", run });
    });
  }
  if (!keys.length) return null;
  const atTwist = new Map();
  const shapesAt = (tw) => {
    if (atTwist.has(tw)) return atTwist.get(tw);
    const place = Object.fromEntries(keys.map(key => [key, [0, 0, tw, 1]])), fr = frameAt(place), out = new Map();
    for (const key of keys) {
      const { z, i } = meta.get(key), isl = fr.islandList(z)[i];
      const rooms = isl ? isl.rooms.filter(r => r.pts && r.pts.length >= 3).map(r => r.pts.map(q => fr.iso(q[0], q[1], z))) : [];
      out.set(key, { rooms, thick: 18, mid: fr.pieceMid(z, i) });
    }
    atTwist.set(tw, out);
    return out;
  };
  const base = shapesAt(0), zs = keys.filter(key => base.get(key).rooms.length);
  if (!zs.length) return null;
  const area = new Map(zs.map(key => [key, base.get(key).rooms.reduce((a, p) => a + polyArea(p), 0)]));
  // A piece at a twist, a size and a lean (degrees on the screen, about its middle: fabricFrame does the same).
  const polysOf = (key, tw, sz, tl = 0) => {
    const sh = shapesAt(tw).get(key); if (!sh) return [];
    const [cx, cy] = sh.mid, a = (tl * Math.PI) / 180, c = Math.cos(a) * sz, si = Math.sin(a) * sz;
    return sh.rooms.map(p => p.map(q => { const dx = q[0] - cx, dy = q[1] - cy; return [cx + dx * c - dy * si, cy + dx * si + dy * c]; }));
  };
  // The twists that keep a piece slanted (slantOf), and the nearest of them to any twist.
  const okTwists = new Map(zs.map(key => [key, twists.filter(t => slantOf(meta.get(key).run + t) <= slant + 1e-9)]));
  const turnGap = (a, b) => { const d = (((a - b) % 180) + 180) % 180; return Math.min(d, 180 - d); };
  const nearTwist = (key, t) => { const ok = okTwists.get(key); return ok.length ? ok.reduce((m, u) => (turnGap(u, t) < turnGap(m, t) ? u : m)) : t; };
  // A twist and a lean that leave too much of a piece square to the screen (squareShare) are never used; a piece whose
  // own walls run every way (a wing at 45°) is held to the least it can do, a little over.
  const squares = new Map(), least = new Map();
  const shareOf = (key, tw, tl) => { const k = `${key}|${tw}|${tl}`; if (!squares.has(k)) squares.set(k, squareShare(polysOf(key, tw, 1, tl))); return squares.get(k); };
  const leastOf = (key) => { if (!least.has(key)) least.set(key, Math.min(...okTwists.get(key).flatMap(t => tilts.map(v => shareOf(key, t, v))))); return least.get(key); };
  const offSquare = (key, tw, tl) => shareOf(key, tw, tl) <= Math.max(PUZZLE.squareMax, leastOf(key) + 0.04);
  const thickOf = () => 18;
  const tabName = (key) => meta.get(key).name;
  const profiles = new Map();
  const profile = (key, tw, sz, tl) => {
    const pk = `${key}|${tw}|${sz}|${tl}`;
    if (!profiles.has(pk)) { const polys = polysOf(key, tw, sz, tl); profiles.set(pk, profileOf(key, meta.get(key).k, polys, 18, tabBox(pieceTab(polys, tabName(key)), tl), cell, gap, area.get(key))); }
    return profiles.get(pk);
  };
  const coverOf = (px, sz) => (zs.reduce((a, z) => a + area.get(z) * sz[z] * sz[z], 0) * px * px) / (stageW * stageH);
  const judge = (tw, sz, tl) => {
    if (zs.some(z => !offSquare(z, tw[z], tl[z]))) return null;
    const pk = packed(zs.map(z => profile(z, tw[z], sz[z], tl[z])).filter(Boolean), cell, stageW, stageH, beam);
    return pk ? { tw: { ...tw }, sz: { ...sz }, tl: { ...tl }, pk, cover: coverOf(pk.px, sz) } : null;
  };
  // Variety: the different twists, and both ways of leaning.
  const kinds = (g) => new Set(Object.values(g.tw).map(t => ((t % 180) + 180) % 180)).size + new Set(Object.values(g.tl).map(Math.sign)).size;
  const better = (a, b) => !!a && (!b || a.cover > b.cover * (1 + variety)
    || (a.cover >= b.cover * (1 - variety) && (kinds(a) > kinds(b) || (kinds(a) === kinds(b) && (a.pk.ordered > b.pk.ordered
      || (a.pk.ordered === b.pk.ordered && a.cover > b.cover))))));
  const ones = () => Object.fromEntries(zs.map(z => [z, 1]));
  // Every piece leans, one way and the next the other, to start with.
  const lean = tilts.filter(v => v !== 0), lean0 = lean.length ? Math.min(...lean.map(Math.abs)) : 0;
  const leans = Object.fromEntries(zs.map((z, i) => [z, i % 2 ? -lean0 : lean0]));
  const leanFor = (key, tw, want) => { for (const v of [...lean].sort((a, b) => Math.abs(a - want) - Math.abs(b - want))) if (offSquare(key, tw, v)) return v; return want; };
  const leansFor = (tw, want) => Object.fromEntries(zs.map(z => [z, leanFor(z, tw[z], want[z])]));
  // 1. one twist for every floor (the nearest that keeps each slanted).
  let best = null;
  const tried = new Set();
  for (const t of twists) {
    const tw = Object.fromEntries(zs.map(z => [z, nearTwist(z, t)])), tk = JSON.stringify(tw);
    if (tried.has(tk)) continue;
    tried.add(tk);
    const got = judge(tw, ones(), leansFor(tw, leans));
    if (better(got, best)) best = got;
    yield best;
  }
  if (!best) return null;
  // 2. every piece its own twist, every mix of the coarse ones (up to four pieces; four with every other one).
  if (zs.length > 1 && zs.length <= 4) {
    const coarse = zs.length === 4 ? PUZZLE.coarse.filter((_, i) => i % 2 === 0) : PUZZLE.coarse;
    const coarseOf = (key) => [...new Set(coarse.map(t => nearTwist(key, t)))];
    const mix = (i, got) => {
      if (i === zs.length) return [got];
      return coarseOf(zs[i]).flatMap(t => mix(i + 1, { ...got, [zs[i]]: t }));
    };
    for (const tw of mix(0, {})) {
      const got = judge(tw, ones(), leansFor(tw, leans));
      if (better(got, best)) best = got;
      yield best;
    }
  }
  // 3. each floor's twist to the nearest 15 degrees, its own size, its own lean: one floor at a time, as long as it gains.
  const spreadOk = (sz) => { const v = Object.values(sz); return Math.max(...v) / Math.min(...v) <= spread + 1e-9; };
  for (let r = 0; r < rounds && zs.length > 1; r++) {
    for (const z of zs) for (const t of okTwists.get(z)) {
      if (t === best.tw[z]) continue;
      const tw = { ...best.tw, [z]: t }, got = judge(tw, best.sz, { ...best.tl, [z]: leanFor(z, t, best.tl[z]) });
      if (better(got, best)) best = got;
      yield best;
    }
    for (const z of zs) for (const v of sizes) {
      if (v === best.sz[z]) continue;
      const sz = { ...best.sz, [z]: v };
      if (!spreadOk(sz)) continue;
      const got = judge(best.tw, sz, best.tl);
      if (better(got, best)) best = got;
      yield best;
    }
    for (const z of zs) for (const v of lean) {
      if (v === best.tl[z]) continue;
      const got = judge(best.tw, best.sz, { ...best.tl, [z]: v });
      if (better(got, best)) best = got;
      yield best;
    }
  }
  // 4. each piece grows into the room left round it, inside the whole's box, drifting a cell where that lets it grow.
  const at = new Map(best.pk.placed.map(q => [q.z, { m: q.m, n: q.n }]));
  const sz = { ...best.sz }, box = { a0: best.pk.minA, b0: best.pk.minB, a1: best.pk.minA + best.pk.w - 1, b1: best.pk.minB + best.pk.h - 1 };
  // The box as big as the stage lets it be at that scale: the side with room to spare is room to grow into.
  {
    const px = best.pk.px, w2 = Math.floor((stageW / px - 2 * PAD_PUZZLE.x) / cell), h2 = Math.floor((stageH / px - PAD_PUZZLE.top - PAD_PUZZLE.bottom) / cell);
    if (w2 > best.pk.w) { box.a0 -= Math.floor((w2 - best.pk.w) / 2); box.a1 = box.a0 + w2 - 1; }
    if (h2 > best.pk.h) { box.b0 -= Math.floor((h2 - best.pk.h) / 2); box.b1 = box.b0 + h2 - 1; }
  }
  // A growing piece carries the whole gap round it; the others are measured as they are (two rasters never disagree).
  const dGap = Math.ceil(gap / cell);
  const cellsNow = (z, v, m, n, d) => { const polys = polysOf(z, best.tw[z], v, best.tl[z]); return cellsOf(polys, thickOf(z), tabBox(pieceTab(polys, tabName(z)), best.tl[z]), cell, d, m, n); };
  const occ = new Map(zs.map(z => [z, cellsNow(z, sz[z], at.get(z).m, at.get(z).n, 0)]));
  // The screen's own buttons (keepOut): cells no piece grows or moves into, as if a piece stood there.
  const kept = new Set(), rects = typeof keepOut === "function" ? keepOut() : keepOut;
  if (Array.isArray(rects)) {
    const px = best.pk.px, ox = box.a0 * cell - PAD_PUZZLE.x, oy = box.b0 * cell - PAD_PUZZLE.top;
    for (const r of rects) {
      if (!Array.isArray(r) || r.length < 4 || !r.every(Number.isFinite)) continue;
      for (let a = Math.floor((ox + r[0] / px) / cell) - 1; a <= Math.floor((ox + r[2] / px) / cell) + 1; a++)
        for (let b = Math.floor((oy + r[1] / px) / cell) - 1; b <= Math.floor((oy + r[3] / px) / cell) + 1; b++) kept.add((a + BASE) * SPAN + (b + BASE));
    }
  }
  if (kept.size) occ.set("~kept", kept);
  const inside = (cells) => { for (const c of cells) { const a = Math.floor(c / SPAN) - BASE, b = (c % SPAN) - BASE; if (a < box.a0 || a > box.a1 || b < box.b0 || b > box.b1) return false; } return true; };
  const clear = (z, cells) => { for (const [y, o] of occ) { if (y === z) continue; for (const c of cells) if (o.has(c)) return false; } return true; };
  const maxSz = () => Math.min(...zs.map(z => sz[z])) * spread;
  // 4a. a piece moves to wherever in the whole's box it can be biggest, the smallest first: the packing left a small
  // floor where it slid in while a hole twice its size stayed empty (2026-12-08: the blank strip between two big ones).
  const A = box.a1 - box.a0 + 1, B = box.b1 - box.b0 + 1;
  const cellsAt = (cells) => [...cells].map(c => [Math.floor(c / SPAN) - BASE, (c % SPAN) - BASE]);
  for (const z of [...zs].sort((a, b) => sz[a] - sz[b])) {
    // Other pieces (1) and the buttons (2), over the box.
    const grid = new Uint8Array(A * B);
    for (const [y, o] of occ) if (y !== z) for (const [a, b] of cellsAt(o)) if (a >= box.a0 && a <= box.a1 && b >= box.b0 && b <= box.b1) grid[(b - box.b0) * A + (a - box.a0)] = y === "~kept" ? 2 : 1;
    const { m: m0, n: n0 } = at.get(z);
    // A piece the packing left under a button moves to where the least of it is under one, as big as it can (down
    // to PUZZLE.sizes' smallest); any other moves only to be bigger, clear of the buttons.
    let under = false;
    for (const c of occ.get(z)) if (kept.has(c)) { under = true; break; }
    let got = null;
    for (let v = Math.floor(maxSz() * 25) / 25; v >= (under ? Math.min(...sizes) : sz[z] + 0.08) - 1e-9; v = Math.round((v - 0.04) * 100) / 100) {
      const raw = cellsAt(cellsNow(z, v, 0, 0, 0)), wide = cellsAt(cellsNow(z, v, 0, 0, dGap));
      let a0 = Infinity, a1 = -Infinity, b0 = Infinity, b1 = -Infinity;
      for (const [a, b] of raw) { a0 = Math.min(a0, a); a1 = Math.max(a1, a); b0 = Math.min(b0, b); b1 = Math.max(b1, b); }
      for (let m = box.a0 - a0; m <= box.a1 - a1; m++) for (let n = box.b0 - b0; n <= box.b1 - b1; n++) {
        const d = Math.abs(m - m0) + Math.abs(n - n0);
        let free = true, hid = 0;
        for (const [a, b] of wide) { const i = a + m - box.a0, j = b + n - box.b0; if (i >= 0 && i < A && j >= 0 && j < B && grid[j * A + i] === 1) { free = false; break; } }
        if (!free) continue;
        for (const [a, b] of raw) { const i = a + m - box.a0, j = b + n - box.b0; if (grid[j * A + i] === 2) hid++; }
        if (!under && hid) continue;
        if (!got || hid < got.hid || (hid === got.hid && v === got.v && d < got.d)) got = { v, m, n, d, hid };
      }
      yield best;
      if (got && !got.hid) break;
    }
    if (got) { sz[z] = got.v; at.set(z, { m: got.m, n: got.n }); occ.set(z, cellsNow(z, got.v, got.m, got.n, 0)); }
  }
  // Where a growing piece may drift to make room for itself, nearest first (up to 3 cells): off an edge, into the middle.
  const DRIFT = [[0, 0]];
  for (let r = 1; r <= 3; r++) for (let dm = -r; dm <= r; dm++) for (let dn = -r; dn <= r; dn++) if (Math.max(Math.abs(dm), Math.abs(dn)) === r) DRIFT.push([dm, dn]);
  for (let pass = 0; pass < 16; pass++) {
    let grew = false;
    // The smallest first: a small floor grows into the room before a big one takes it.
    for (const z of [...zs].sort((a, b) => sz[a] - sz[b])) {
      const v = Math.round((sz[z] + 0.04) * 100) / 100;
      if (v > maxSz() + 1e-9) continue;
      const { m, n } = at.get(z);
      for (const [dm, dn] of DRIFT) {
        const raw = cellsNow(z, v, m + dm, n + dn, 0);
        if (!inside(raw) || !clear(z, cellsNow(z, v, m + dm, n + dn, dGap))) continue;
        sz[z] = v; at.set(z, { m: m + dm, n: n + dn }); occ.set(z, raw); grew = true; break;
      }
    }
    yield best;
    if (!grew) break;
  }
  const place = {};
  for (const z of zs) place[z] = [at.get(z).m * cell, at.get(z).n * cell, best.tw[z], sz[z], best.tl[z]];
  return { place, px: best.pk.px, cover: coverOf(best.pk.px, sz) };
}
export function puzzleLayout(frameAt, stageW, stageH, opts = {}) {
  const it = puzzleSteps(frameAt, stageW, stageH, opts);
  for (;;) { const r = it.next(); if (r.done) return r.value || null; }
}
/** The same, worked out in slices of about `slice` ms between which the page carries on. */
export function puzzleLayoutAsync(frameAt, stageW, stageH, opts = {}, slice = 30) {
  return new Promise((resolve) => {
    let it;
    try { it = puzzleSteps(frameAt, stageW, stageH, opts); } catch (_) { resolve(null); return; }
    const run = () => {
      const t0 = Date.now();
      try {
        for (;;) { const r = it.next(); if (r.done) { resolve(r.value || null); return; } if (Date.now() - t0 > slice) break; }
      } catch (_) { resolve(null); return; }
      setTimeout(run, 0);
    };
    run();
  });
}

/** The box round some rooms' outlines ([[x, y], ...] each, screen pixels), or null. */
export function roomsBox(polys) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const poly of polys || []) for (const [x, y] of poly || []) {
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
  }
  return Number.isFinite(x0) && x1 > x0 && y1 > y0 ? { x0, y0, x1, y1 } : null;
}
