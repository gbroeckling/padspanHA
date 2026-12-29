// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A room scan lined up with its plan by hand (owner, 2026-12-20: "Also when there is a question about the map and lidar
// scan, have a tool for overlay alignment and maybe tie point to another map"). Opened from the scan's correction card
// (scan_correct.js) wherever the fit has a question (a poor match, a stretch, no room to match, a room that could lie
// either way round), and quietly on any correction. The two ways Mapping → Line up floors lines a plan up:
//   Lay it over the plan: the scan's walls and outline over the plan's picture, see-through. One finger (or the mouse)
//     drags the scan, buttons turn it, and buttons stretch the plan under it across and down, about the spot under the
//     scan (the scan is in true metres and keeps its size). As in Line up floors, turning and stretching are buttons.
//   Tie points: the same spot tapped on the scan and on a map of its floor, as many pairs as wanted (Point Align's way).
//     Each pair's miss is said in cm, worked out by the server from a fit made without it (so one bad tap can't spread
//     over the good ones); the one off the most is named, and its tick can leave it out (never done for the owner).
//     Two pairs have no check yet; points that don't spread across and down make that direction's scale a guess.
//     A tap near a known corner (the scan's walls, a traced room, the robovac's own rooms) lands on it, ringed; a press
//     that moves pans instead. One pair can be a check point: left out of the fit, said by its miss. On a robovac's map,
//     Mirror shows its picture the other way round (the points stay its own), and a scan and the map that disagree on
//     size say so (neither size is changed).
// The map it is lined up with is picked: the plan of the matched room (the default), another plan of the floor, or a
// measured map (another room scan, the robovac's map), against which only the scan turns and moves.
// Nothing here writes. Every line-up goes to the server's preview (scan_correct.py _prepare_hand); only "Correct the
// plan" (or "Place the scan") changes anything, through the automatic correction's own backup, carry-along and Undo.
// The plan editor hands in the placement maths (opts.place: stack_transform's mapFracToMetres and metresToMapFrac) and
// the placements (opts.tfs); this file reads neither itself (tests/test_photo_divorce.py).

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { btn, P, MUTED, row } = PM;
const { t } = await import(`./i18n.js${V}`);
const SAID = await import(`./scan_words.js${V}`);       // the server's sentences, in the page's language

export const TURNS = [-90, -15, -1, 1, 15, 90];     // the scan's turn buttons, in degrees
export const SNAP_PX = 24;                          // a tap this near a known corner (a fingertip, on the screen) lands on it
export const DRAG_PX = 8;                           // a press that moves further than this pans the picture: no tap
export const STRETCH = [-10, -1, 1, 10];            // the plan's stretch buttons, in % of its size
export const FACTOR = [0.25, 4];                    // scan_correct.py FACTOR: the plan stretched no further
const NS = "http://www.w3.org/2000/svg";
const r4 = (v) => Math.round(v * 1e4) / 1e4, r5 = (v) => Math.round(v * 1e5) / 1e5, r6 = (v) => Math.round(v * 1e6) / 1e6;
const wrap = (a) => Math.atan2(Math.sin(a), Math.cos(a));
const turn = (p, a) => [p[0] * Math.cos(a) - p[1] * Math.sin(a), p[0] * Math.sin(a) + p[1] * Math.cos(a)];

// ── The overlay's maths (pure): everything in the plan's own metres, before its turn ─────────────────────────────────
// The plan as stretched by `k` = [across, down]: its scales times k, its lean as it is (a placement with no origin and
// no turn, through the editor's own placement maths).
const frame = (tf, k) => ({ origin_x_m: 0, origin_y_m: 0, rotation_rad: 0, shear_rad: Number(tf.shear_rad || 0),
  scale_x_m: Number(tf.scale_x_m) * k[0], scale_y_m: Number(tf.scale_y_m) * k[1] });
/** A spot of the plan's picture (fractions) in the plan's own metres, the plan stretched by k. */
export const planSpot = (place, tf, k, f) => place.toMetres(frame(tf, k), f[0], f[1]);
/** ...and back: the spot of the picture at a point of the plan's own metres. */
export const planFrac = (place, tf, k, p) => place.toFrac(frame(tf, k), p[0], p[1]);
/** Where a spot of the scan (its own metres) lies, in the plan's own metres: the scan's room's middle `c` on the
 *  plan's spot `ov.at`, turned `ov.turn_rad`, the plan stretched by `ov.factor` (the server's overlay, _overlay_rel). */
export function scanSpot(place, tf, ov, c, q) {
  const L = planSpot(place, tf, ov.factor, ov.at), r = turn([q[0] - c[0], q[1] - c[1]], ov.turn_rad);
  return [L[0] + r[0], L[1] + r[1]];
}
/** The overlay with the scan dragged by d (metres, in the plan's own frame): the spot of the picture under its middle. */
export function dragged(place, tf, ov, d) {
  const L = planSpot(place, tf, ov.factor, ov.at), f = planFrac(place, tf, ov.factor, [L[0] + d[0], L[1] + d[1]]);
  return f ? { ...ov, at: [r5(f[0]), r5(f[1])] } : ov;
}
/** ...the plan stretched by pct % across (i 0) or down (i 1), about the spot under the scan's middle, which stays
 *  under it; never past FACTOR of its size now. */
export function stretched(ov, i, pct) {
  const k = ov.factor.slice();
  k[i] = Math.min(FACTOR[1], Math.max(FACTOR[0], r4(k[i] * (1 + pct / 100))));
  return { ...ov, factor: k };
}
/** ...the scan turned by deg degrees about its room's middle. */
export const turnedBy = (ov, deg) => ({ ...ov, turn_rad: r6(wrap(ov.turn_rad + deg * Math.PI / 180)) });

/** Of the tie points used (`on[i]` true), the one that misses the most and by how much, and how closely the others agree:
 *  {i, cm, within, stands} (`stands`: 5 cm or more, and half as much again as any other: worth leaving out), or null
 *  while fewer than three are used (no miss yet). `misses`: the server's, in cm, one per pair. */
export function worst(misses, on) {
  const used = (misses || []).map((m, i) => [m, i]).filter(([m, i]) => on[i] === true && typeof m === "number");
  if (used.length < 3) return null;
  const [cm, i] = used.reduce((a, b) => (b[0] > a[0] ? b : a));
  const within = Math.max(...used.filter(([, j]) => j !== i).map(([m]) => m));
  return { i, cm, within, stands: cm >= 5 && cm >= 1.5 * within };
}

/** What lining the scan up with map `m` (one of the server's floor maps) changes, in plain words. */
export function choiceWords(m) {
  if (!m) return "";
  return m.kind === "plan"
    ? t("Corrects the size of {map} and where it sits; everything drawn on it keeps its spot on the picture. The scan keeps its size.", { map: m.name })
    : t("{map} is measured too, so no size changes: the points only turn and move the scan to where {map} has it. Nothing on the plans moves.", { map: m.name });
}
const kindWord = (m) => (m.kind === "scan" ? t("a room scan") : m.kind === "robovac" ? t("the robovac's map") : "");
/** The note for a line-up whose map has changed since it was made (the server's undo.hand.changed). */
export const changedWords = () => t("The map it was lined up with has changed since, so its points may not match it now.");

/** Pure. A tap at `p` (fractions of a picture `w` x `h` screen pixels) on the nearest of `corners` within SNAP_PX:
 *  {p, snap: true}; else where it was tapped, {p, snap: false}. */
export function snapTo(p, corners, w, h) {
  let best = null, bd = 1;
  for (const c of corners || []) {
    const d = ((c[0] - p[0]) * w / SNAP_PX) ** 2 + ((c[1] - p[1]) * h / SNAP_PX) ** 2;
    if (d <= bd) { bd = d; best = c; }
  }
  return best ? { p: [best[0], best[1]], snap: true } : { p: p.slice(), snap: false };
}

// ── State ────────────────────────────────────────────────────────────────────
/** Open the line-up on the card's state `s` (scan_correct.js st): with the plan of the matched room, else the first plan
 *  of the floor, else the first map. `pv`: the card's preview (its maps, its room). `saved`: a correction's own line-up
 *  (its ledger's, through the preview's undo: the map, its tie points and which were used, or its overlay), opened
 *  again as it was. */
export function open(ctx, s, pv, saved) {
  const maps = Array.isArray(pv && pv.maps) ? pv.maps : [];
  const back = saved && maps.find(m => m.id === saved.with);
  const first = back || maps.find(m => m.id === (pv && pv.map_id) && m.kind === "plan") || maps.find(m => m.kind === "plan") || maps[0];
  const pairs = back && Array.isArray(saved.pairs) ? saved.pairs.map(p => [p[0].slice(), p[1].slice(), p[2] === "check" ? "check" : p[2] !== false]) : [];
  // A saved overlay's stretch was of the plan's size before its correction, and is offered again only while that
  // correction is in place: the plan has that size now, so it opens at [1, 1] (sent again, it would stretch it twice).
  const ov = back && saved.overlay ? { factor: [1, 1], turn_rad: saved.overlay.turn_rad, at: saved.overlay.at.slice() } : null;
  s.hand = { with: first ? first.id : null, maps, room: pv && pv.room, roomMap: pv && pv.map_id,
    mode: first && first.kind === "plan" && !(back && pairs.length) ? "overlay" : "points",
    ov, f0: ov ? ov.at.slice() : null, pairs, pending: {}, hv: null, busy: false, outline: null, msg: "", zoom: { scan: 1, other: 1 }, win: { scan: {}, other: {} },
    mirror: false, changed: !!(back && saved.changed) };
  ask(ctx, s);
}

const withMap = (h) => (h.maps || []).find(m => m.id === h.with) || null;

/** What the server is asked: the map, the room traced on it (when it is the matched room's plan), the outline chosen,
 *  and the line-up as it stands (the overlay, or the tie points once there are two; else nothing: where it starts). */
export function request(s) {
  const h = s.hand, q = { type: "padspan_ha/scan_correct_preview", scan_id: s.open, map_id: h.with };
  if (h.room && h.roomMap === h.with) q.room = h.room;
  if (h.outline) q.outline = h.outline;
  const hand = { with: h.with };
  if (h.mode === "overlay" && h.ov) hand.overlay = { factor: h.ov.factor.slice(), turn_rad: h.ov.turn_rad, at: h.ov.at.slice() };
  else if (h.mode === "points" && h.pairs.length >= 2) hand.pairs = h.pairs.map(p => [p[0].slice(), p[1].slice(), p[2] === "check" ? "check" : p[2] !== false]);
  q.hand = hand;
  return q;
}

async function ask(ctx, s) {
  const h = s.hand;
  if (!h || !h.with) { ctx.actions.renderRooms(); return; }
  h.busy = true; ctx.actions.renderRooms();
  let r;
  try { r = await ctx.actions.callWS(request(s)); } catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  if (s.hand !== h) return;                          // closed, or opened again, meanwhile
  h.busy = false; h.hv = r || { ok: false };
  const ov = r && r.ok !== false && r.hand && r.hand.overlay;
  if (ov && h.mode === "overlay" && !h.ov) { h.ov = { factor: ov.factor.slice(), turn_rad: ov.turn_rad, at: ov.at.slice() }; h.f0 = ov.at.slice(); }
  if (ov && !h.f0) h.f0 = ov.at.slice();
  // The scan's outline and the traced room, kept from the last answer that had them: a refused line-up still draws.
  if (r && r.hand && Array.isArray(r.hand.outline_m)) h.shape = { outline_m: r.hand.outline_m, centre_m: r.hand.centre_m, drawn: r.hand.drawn, corners: r.hand.corners, box: !!r.hand.box };
  if (r && r.ok !== false && r.outline && r.outline.chosen) h.outline = r.outline.chosen;
  ctx.actions.renderRooms();
}

function pick(ctx, s, id) {
  const h = s.hand, m = (h.maps || []).find(x => x.id === id);
  if (!m || h.busy) return;
  Object.assign(h, { with: id, mode: m.kind === "plan" ? h.mode : "points", ov: null, f0: null, pairs: [], pending: {}, hv: null, shape: null, outline: null, msg: "",
    mirror: false, changed: false });
  ask(ctx, s);
}

function setMode(ctx, s, mode) {
  const h = s.hand;
  if (h.busy || h.mode === mode) return;
  // From the tie points to the overlay: it starts where the points put the scan (the server says so as an overlay).
  const now = mode === "overlay" && h.hv && h.hv.ok !== false && h.hv.fit && h.hv.hand && h.hv.hand.overlay;
  if (now) { h.ov = { factor: now.factor.slice(), turn_rad: now.turn_rad, at: now.at.slice() }; h.f0 = now.at.slice(); }
  h.mode = mode; h.hv = null;
  ask(ctx, s);
}

function change(ctx, s, ov) { const h = s.hand; if (h.busy) return; h.ov = ov; ask(ctx, s); }

async function apply(ctx, s, done, tell) {
  const h = s.hand, q = request(s);
  q.type = "padspan_ha/scan_correct_apply";
  h.busy = true; h.msg = ""; ctx.actions.renderRooms();
  let r;
  try { r = await ctx.actions.callWS(q); } catch (e) { r = { ok: false, message: (e && e.message) || t("That didn't work. Try again in a moment.") }; }
  // Done, it stays busy: the card closes the line-up at once (corrected), so nothing offers Correct again meanwhile.
  if (!r || r.ok === false) { tell("refused_" + (r && r.code)); h.busy = false; h.msg = SAID.said(r); ctx.actions.renderRooms(); return; }
  await done(r);
}

// ── Drawing ──────────────────────────────────────────────────────────────────
function svgEl(tag, attrs) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  return n;
}

/** The overlay: the plan's picture stretched by the overlay's factors, the scan over it, see-through; one finger or the
 *  mouse drags the scan (the scan moves under it while it is dragged, and the server is asked once it is let go). */
function overlayStage(ctx, s, opts, scanMap, plan) {
  const { el } = ctx.helpers, h = s.hand, hd = h.shape || {}, ov = h.ov, tf = (opts.tfs || {})[plan.id], place = opts.place;
  const box = el("div", { "data-lineup": "stage", style: "position:relative;width:100%;max-width:520px;aspect-ratio:1;max-height:60vh;margin:6px auto;background:#0b1410;border-radius:6px;overflow:hidden;touch-action:none" });
  if (!ov || !tf || !place || !Array.isArray(hd.outline_m)) return box;
  const scanTf = (opts.tfs || {})[scanMap.id] || {}, A = Number(scanTf.scale_x_m) || 1, D = Number(scanTf.scale_y_m) || 1;
  const c = hd.centre_m || [A / 2, D / 2], f0 = h.f0 || ov.at;
  const mid = planSpot(place, tf, ov.factor, f0), half = 0.8 * Math.max(A, D) + 0.5;
  const svg = svgEl("svg", { viewBox: [mid[0] - half, mid[1] - half, 2 * half, 2 * half].map(v => v.toFixed(3)).join(" "),
    preserveAspectRatio: "xMidYMid meet", style: "position:absolute;left:0;top:0;width:100%;height:100%", "data-lineup": "overlay" });
  const sn = Math.sin(Number(tf.shear_rad || 0)), cs = Math.cos(Number(tf.shear_rad || 0));
  const kx = Number(tf.scale_x_m) * ov.factor[0], ky = Number(tf.scale_y_m) * ov.factor[1];
  const planG = svgEl("g", { transform: `matrix(${kx} 0 ${-ky * sn} ${ky * cs} 0 0)`, "data-lineup": "plan" });
  const url = ctx.helpers.mapImageUrl ? ctx.helpers.mapImageUrl(plan) : null;
  if (url) planG.appendChild(svgEl("image", { href: url, x: 0, y: 0, width: 1, height: 1, preserveAspectRatio: "none", opacity: "0.9" }));
  svg.appendChild(planG);
  if (Array.isArray(hd.drawn) && hd.drawn.length >= 3) {
    svg.appendChild(svgEl("polygon", { points: hd.drawn.map(f => planSpot(place, tf, ov.factor, f).map(v => v.toFixed(3)).join(",")).join(" "),
      style: "fill:none;stroke:#fbbf24;stroke-width:2;stroke-dasharray:6 4;vector-effect:non-scaling-stroke", "data-lineup": "drawn" }));
  }
  const L = planSpot(place, tf, ov.factor, ov.at);
  const pose = (at) => `translate(${at[0].toFixed(4)} ${at[1].toFixed(4)}) rotate(${(ov.turn_rad * 180 / Math.PI).toFixed(3)}) translate(${-c[0]} ${-c[1]})`;
  const scanG = svgEl("g", { transform: pose(L), "data-lineup": "scan", style: "cursor:grab" });
  const surl = ctx.helpers.mapImageUrl ? ctx.helpers.mapImageUrl(scanMap) : null;
  if (surl) scanG.appendChild(svgEl("image", { href: surl, x: 0, y: 0, width: A, height: D, preserveAspectRatio: "none", opacity: "0.55" }));
  // A scan with no room outline (the server's `box`): the box round its walls, a frame only, the walls drawn inside it.
  scanG.appendChild(svgEl("polygon", { points: hd.outline_m.map(q => q.join(",")).join(" "),
    style: hd.box ? "fill:none;stroke:#52b788;stroke-width:1.5;stroke-dasharray:4 4;vector-effect:non-scaling-stroke"
      : "fill:rgba(82,183,136,0.22);stroke:#52b788;stroke-width:2.5;vector-effect:non-scaling-stroke" }));
  svg.appendChild(scanG);
  box.appendChild(svg);
  // A drag: the scan follows the pointer (metres per screen pixel from the drawing's own size), the server is asked
  // when it is let go. A second finger puts it back (as Measure's ends do: a pinch is not a drag).
  let drag = null;
  // "meet" draws it by the stage's smaller side, so both ways take that side's metres per pixel.
  const at = (e) => { const r = svg.getBoundingClientRect(), px = r ? Math.min(r.width, r.height) : 0;
    return px > 0 ? [(e.clientX - drag.x) * 2 * half / px, (e.clientY - drag.y) * 2 * half / px] : null; };
  svg.addEventListener("pointerdown", (e) => {
    if (h.busy) return;
    if (drag) { scanG.setAttribute("transform", pose(L)); drag = null; return; }
    drag = { x: e.clientX, y: e.clientY, id: e.pointerId, ov: null };
    try { if (svg.setPointerCapture && e.pointerId !== undefined) svg.setPointerCapture(e.pointerId); } catch (_) { /* not capturable */ }
    if (e.preventDefault) e.preventDefault();
  });
  svg.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const d = at(e);
    if (!d) return;
    drag.ov = dragged(place, tf, ov, d);
    scanG.setAttribute("transform", pose([L[0] + d[0], L[1] + d[1]]));
  });
  const drop = (e) => {
    if (!drag || (e && e.pointerId !== drag.id)) return;
    const moved = drag.ov;
    drag = null;
    if (moved) change(ctx, s, moved);
  };
  svg.addEventListener("pointerup", drop);
  svg.addEventListener("pointercancel", (e) => { if (drag && e && e.pointerId === drag.id) { drag = null; scanG.setAttribute("transform", pose(L)); } });
  return box;
}

function overlayControls(ctx, s) {
  const { el } = ctx.helpers, h = s.hand, ov = h.ov;
  if (!ov) return el("div", {});
  const label = (text) => el("span", { style: "font-size:12px;color:#94a3b8;min-width:92px" }, text);
  const turnRow = row(ctx, [label(t("Turn the scan:")), ...TURNS.map(d => btn(ctx, (d > 0 ? "+" : "−") + Math.abs(d) + "°",
    () => change(ctx, s, turnedBy(h.ov, d)), { disabled: h.busy, attrs: { "data-lineup": "turn" + d } }))], "margin:4px 0");
  const stretchRow = (i, text) => row(ctx, [label(text), ...STRETCH.map(p => btn(ctx, (p > 0 ? "+" : "−") + Math.abs(p) + "%",
    () => change(ctx, s, stretched(h.ov, i, p)), { disabled: h.busy, attrs: { "data-lineup": (i ? "down" : "across") + p } }))], "margin:4px 0");
  return el("div", { "data-lineup": "controls" }, [
    MUTED(ctx, t("Drag the scan onto its room on the plan, turn it, then stretch the plan under it until the walls meet. The scan keeps its true size.")),
    turnRow, stretchRow(0, t("The plan across:")), stretchRow(1, t("The plan down:")),
    el("div", { "data-lineup": "readout", style: "font-size:12px;color:#cbd5e1;margin:4px 0" },
      t("The plan at {x}% across and {y}% down of its size now; the scan turned {deg}°.",
        { x: Math.round(ov.factor[0] * 1000) / 10, y: Math.round(ov.factor[1] * 1000) / 10, deg: Math.round(ov.turn_rad * 1800 / Math.PI) / 10 }))]);
}

/** One picture to tap on: the map's picture, the corners a tap snaps to (faint), its tie points numbered, a point on a
 *  corner ringed, the one waiting for its pair ringed too. A tap places a point (on a corner within SNAP_PX); a press
 *  that moves more than DRAG_PX pans the picture instead. `mirror`: the picture shown the other way round across, the
 *  points still the map's own (a robovac's map whose picture reads the other way). */
function tapPicture(ctx, s, side, map, pts, wait, mirror) {
  const { el } = ctx.helpers, h = s.hand, z = h.zoom[side] || 1, corners = ((h.shape || {}).corners || {})[side] || [];
  const { pic, layer, H } = PM.planFrame(ctx, map, "cursor:crosshair;touch-action:pinch-zoom", z);
  if (mirror) { const im = pic.querySelector ? pic.querySelector("img") : null; if (im) im.style.transform = "scaleX(-1)"; }
  const shown = (p) => (mirror ? [1 - p[0], p[1]] : p);
  const svg = svgEl("svg", { viewBox: `0 0 1000 ${H}`, preserveAspectRatio: "none", style: "position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none" });
  const u = (v) => (v / z).toFixed(1), xy = (p) => { const q = shown(p); return [(q[0] * 1000).toFixed(1), (q[1] * H).toFixed(1)]; };
  for (const c of corners) { const [x, y] = xy(c); svg.appendChild(svgEl("circle", { cx: x, cy: y, r: u(5), fill: "#7dd3fc", "fill-opacity": "0.45", "data-lineup-corner": "1" })); }
  const dot = (p, n, ring, snapped) => {
    const [x, y] = xy(p);
    if (snapped) svg.appendChild(svgEl("rect", { x: (Number(x) - 22 / z).toFixed(1), y: (Number(y) - 22 / z).toFixed(1), width: u(44), height: u(44), fill: "none",
      stroke: "#22d3ee", "stroke-width": u(4), "data-lineup-snapped": side + n }));
    svg.appendChild(svgEl("circle", { cx: x, cy: y, r: u(ring ? 18 : 12), fill: ring ? "none" : "#f59e0b", stroke: ring ? "#f59e0b" : "#ffffff",
      "stroke-width": u(4), "data-lineup-pt": side + n }));
    const tx = svgEl("text", { x, y: (Number(y) - 26 / z).toFixed(1), "text-anchor": "middle", "font-size": u(26), "font-weight": "700", fill: "#ffffff",
      stroke: "#000000", "stroke-width": u(5), "paint-order": "stroke" });
    tx.textContent = String(n);
    svg.appendChild(tx);
  };
  pts.forEach((p, i) => dot(p.p, i + 1, false, p.snap));
  if (wait) dot(wait.p, pts.length + 1, true, wait.snap);
  layer.appendChild(svg);
  layer.setAttribute("data-lineup", "tap-" + side);
  const view = el("div", { style: "overflow:auto;max-width:100%;max-height:50vh" }, [pic]);
  const keepMiddle = PM.keptWindow(view, h.win[side], z);               // Measure's window: its place kept through every redraw
  // A press that moves is a pan of the window, not a tap: the click it ends in is not taken.
  let press = null;
  layer.addEventListener("pointerdown", (e) => { press = { x: e.clientX, y: e.clientY, id: e.pointerId, l: Number(view.scrollLeft) || 0, t: Number(view.scrollTop) || 0, moved: false }; });
  layer.addEventListener("pointermove", (e) => {
    if (!press || e.pointerId !== press.id) return;
    const dx = e.clientX - press.x, dy = e.clientY - press.y;
    if (Math.abs(dx) + Math.abs(dy) > DRAG_PX) press.moved = true;
    if (press.moved) { view.scrollLeft = Math.max(0, press.l - dx); view.scrollTop = Math.max(0, press.t - dy); }
  });
  layer.addEventListener("click", (e) => {
    const moved = press && press.moved;
    press = null;
    if (moved || h.busy) return;
    const r = layer.getBoundingClientRect();
    if (!r || !r.width || !r.height) return;
    const f = shown([(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height].map(v => Math.max(0, Math.min(1, v))));
    const got = snapTo(f, corners, r.width, r.height);
    h.pending[side] = { p: got.p.map(v => Math.round(v * 1e4) / 1e4), snap: got.snap };
    if (h.pending.scan && h.pending.other) {
      h.pairs.push([h.pending.scan.p, h.pending.other.p, true, h.pending.scan.snap, h.pending.other.snap]);
      h.pending = {};
      ask(ctx, s);
    } else ctx.actions.renderRooms();
  });
  const zoomTo = (nz) => { keepMiddle(nz); h.zoom[side] = nz; ctx.actions.renderRooms(); };
  return el("div", { style: "flex:1;min-width:240px" }, [
    el("div", { style: "font-size:12px;font-weight:600;color:#e2e8f0;margin:4px 0" }, side === "scan" ? t("The scan") : map.name || ""),
    view,
    row(ctx, [MUTED(ctx, t("Zoom:")),
      btn(ctx, "−", () => zoomTo(Math.max(1, z - 1)), { disabled: z <= 1, attrs: { "data-lineup": "zoom-out-" + side, "aria-label": t("Smaller") } }),
      btn(ctx, "+", () => zoomTo(Math.min(PM.ZOOM_MAX, z + 1)), { disabled: z >= PM.ZOOM_MAX, attrs: { "data-lineup": "zoom-in-" + side, "aria-label": t("Bigger") } })], "margin:0")]);
}

function pointsPart(ctx, s, scanMap, other, kind, tell) {
  const { el } = ctx.helpers, h = s.hand, hv = h.hv || {}, hd = (hv.ok !== false && hv.hand) || {};
  const misses = Array.isArray(hd.misses_cm) && hd.misses_cm.length === h.pairs.length ? hd.misses_cm : null;
  const on = h.pairs.map(p => p[2] === true), used = on.filter(Boolean).length, checkAt = h.pairs.findIndex(p => p[2] === "check");
  const n = h.pairs.length + 1, next = h.pending.scan ? t("Now tap point {n} on {map}.", { n, map: other.name })
    : h.pending.other ? t("Now tap point {n} on the scan.", { n }) : t("Tap point {n} on the scan, then the same point on {map}.", { n, map: other.name });
  const robovac = kind === "robovac";
  const wrap = el("div", { "data-lineup": "points" }, [
    MUTED(ctx, t("Tap a spot you can find on both, such as a corner or the edge of a door, on the scan and then on {map}. Two pairs give one scale both ways; three or more, spread across and down, give each direction its own. The four corners of the room are best.", { map: other.name })),
    el("div", { "data-lineup": "coach", style: "font-size:12px;color:#94a3b8;margin:2px 0" }, t("Pick corners far apart; door frames and bare wall corners, not kitchen runs or furniture.")),
    el("div", { "data-lineup": "next", style: "font-size:13px;color:#fbbf24;margin:4px 0" }, next)]);
  if (robovac) {
    wrap.appendChild(row(ctx, [btn(ctx, h.mirror ? t("Show the robovac's map as it is") : t("Mirror the robovac's map"), () => { h.mirror = !h.mirror; if (h.mirror) tell("mirror"); ctx.actions.renderRooms(); },
      { attrs: { "data-lineup": "mirror" } }), MUTED(ctx, t("Mirror only shows its picture the other way round, to find the same corners; its points stay its own."))], "margin:2px 0"));
  }
  wrap.appendChild(el("div", { style: "display:flex;gap:10px;flex-wrap:wrap;align-items:flex-start" }, [
    tapPicture(ctx, s, "scan", scanMap, h.pairs.map(p => ({ p: p[0], snap: !!p[3] })), h.pending.scan, false),
    tapPicture(ctx, s, "other", other, h.pairs.map(p => ({ p: p[1], snap: !!p[4] })), h.pending.other, robovac && h.mirror)]));
  if (!h.pairs.length) return wrap;
  const w = misses ? worst(misses, on) : null;
  const list = el("ol", { "data-lineup": "pairs", style: "margin:6px 0 6px 18px;padding:0;font-size:13px;color:#cbd5e1" });
  h.pairs.forEach((p, i) => {
    const m = misses ? misses[i] : null, check = p[2] === "check";
    const said = check ? (typeof m === "number" ? t("Check point: {cm} cm off", { cm: m }) : t("Check point"))
      : typeof m !== "number" ? t("Point {n}", { n: i + 1 }) : p[2] === false ? t("Point {n}, left out: {cm} cm from where the others put it", { n: i + 1, cm: m })
        : t("Point {n}: {cm} cm off", { n: i + 1, cm: m });
    const tick = el("input", { type: "checkbox", "data-lineup": "use", "aria-label": t("Use point {n}", { n: i + 1 }) });
    tick.checked = p[2] === true;
    if (h.busy || check) tick.disabled = true;
    tick.addEventListener("change", () => { if (!h.busy) { p[2] = !!tick.checked; ask(ctx, s); } });
    const asCheck = btn(ctx, check ? t("Use it in the fit") : t("Check only"), () => {
      if (h.busy) return;
      h.pairs.forEach((o, j) => { if (j !== i && o[2] === "check") o[2] = true; });
      p[2] = check ? true : "check";
      if (!check) tell("check_point");
      ask(ctx, s);
    }, { disabled: h.busy, attrs: { "data-lineup": "check-only" } });
    list.appendChild(el("li", { "data-lineup": "pair", style: "margin:2px 0" + (w && w.stands && w.i === i ? ";color:#f59e0b;font-weight:600" : "") + (check ? ";color:#7dd3fc" : "") }, [
      tick, el("span", {}, " " + said + " "), asCheck, " ",
      btn(ctx, t("Remove"), () => { if (!h.busy) { h.pairs.splice(i, 1); ask(ctx, s); } }, { disabled: h.busy, attrs: { "data-lineup": "remove" } })]));
  });
  wrap.appendChild(list);
  // How well the points agree: no check with two; the one off the most named, and leaving it out suggested (never done).
  const says = el("div", { "data-lineup": "check", style: "font-size:12px;color:#cbd5e1;line-height:1.5" });
  if (checkAt >= 0 && misses && typeof misses[checkAt] === "number") {
    says.appendChild(el("div", { "data-lineup": "check-said", style: "color:#7dd3fc;font-weight:600" }, t("Check point: {cm} cm off", { cm: misses[checkAt] })));
  }
  if (used === 2 && checkAt < 0) says.appendChild(el("div", {}, t("No check yet: add a third point.")));
  else if (w) {
    says.appendChild(el("div", {}, t("Point {n} is {cm} cm off; the others agree within {within} cm.", { n: w.i + 1, cm: w.cm, within: w.within })));
    if (w.stands) says.appendChild(el("div", { style: "color:#f59e0b" }, t("If point {n} was tapped wrong, untick it to leave it out, or remove it.", { n: w.i + 1 })));
    if (used === 3 && hd.scales === "two") says.appendChild(el("div", {}, t("Three points are a thin check: tap the room's four corners for a good one.")));
  }
  if (hd.guess === "across") says.appendChild(el("div", { style: "color:#f59e0b" }, t("The points don't spread across the plan, so its size across is a guess, taken from down. Tap a point further across.")));
  else if (hd.guess === "down") says.appendChild(el("div", { style: "color:#f59e0b" }, t("The points don't spread down the plan, so its size down is a guess, taken from across. Tap a point further down.")));
  else if (hd.why_one === "not_spread") says.appendChild(el("div", { style: "color:#f59e0b" }, t("The points don't spread across or down the plan, so its size is a guess. Tap points further apart.")));
  if (typeof hd.size_off_pct === "number") {
    says.appendChild(el("div", { "data-lineup": "size-off", style: "color:#f59e0b" }, t("The scan and {map} disagree on size by {pct}%; one of them is off.", { map: other.name, pct: Math.round(Math.abs(hd.size_off_pct)) })));
  }
  wrap.appendChild(says);
  wrap.appendChild(row(ctx, [btn(ctx, t("Remove them all"), () => { if (!h.busy) { h.pairs = []; h.pending = {}; ask(ctx, s); } },
    { disabled: h.busy, attrs: { "data-lineup": "clear" } })]));
  return wrap;
}

/** The line-up, inside the card: what it is lined up with, the way, the tool, and what it would do (`parts`: the card's
 *  own blocks, so a line-up's preview reads as the automatic one's, and its usage-report word, `tell`: the line-up opened,
 *  by its way and the kind of map it is with, a refusal by its code). `done(answer)`: the card's, after a correction. */
export function section(ctx, s, scanMap, maps, opts, parts, done) {
  const { el } = ctx.helpers, h = s.hand, other = withMap(h), hv = h.hv;
  const box = el("div", { "data-lineup": "section", style: "margin-top:8px;padding-top:8px;border-top:1px solid #1a4228" });
  box.appendChild(el("div", { style: "font-weight:700;font-size:13px;color:#e2e8f0" }, t("Line it up by hand")));
  const close = btn(ctx, t("Back to the check"), () => { s.hand = null; ctx.actions.renderRooms(); }, { attrs: { "data-lineup": "close" } });
  parts.tell("hand_opened");
  if (!other) { box.appendChild(P(ctx, t("No map of this floor has a size yet to line the scan up with."))); box.appendChild(row(ctx, [close])); return box; }
  parts.tell(h.mode === "overlay" && other.kind === "plan" ? "hand_overlay" : "hand_points");
  parts.tell("hand_with_" + other.kind);
  if (hv && hv.ok === false) parts.tell("refused_" + hv.code);
  const sel = el("select", { "data-lineup": "with", style: "font-size:12px;max-width:100%" });
  for (const m of h.maps) {
    const o = el("option", { value: m.id }, m.kind === "plan" ? (m.id === h.roomMap && h.room ? t("{map}, where {room} is traced", { map: m.name, room: h.room }) : m.name)
      : t("{map} ({kind})", { map: m.name, kind: kindWord(m) }));
    o.value = m.id;
    if (m.id === h.with) o.selected = true;
    sel.appendChild(o);
  }
  if (h.busy) sel.disabled = true;
  sel.addEventListener("change", () => pick(ctx, s, sel.value));
  box.appendChild(row(ctx, [el("span", { style: "font-size:13px;color:#cbd5e1" }, t("Line the scan up with:")), sel]));
  box.appendChild(MUTED(ctx, choiceWords(other)));
  if (h.changed) box.appendChild(P(ctx, changedWords(), "color:#f59e0b"));
  if (other.kind === "plan") {
    const tab = (mode, text) => btn(ctx, text, () => setMode(ctx, s, mode), { primary: h.mode === mode, disabled: h.busy, attrs: { "data-lineup": "mode-" + mode } });
    box.appendChild(row(ctx, [tab("overlay", t("Lay it over the plan")), tab("points", t("Tie points"))]));
  }
  const planMap = (maps || []).find(m => m.id === other.id) || { id: other.id, name: other.name };
  if (h.mode === "overlay" && other.kind === "plan") {
    box.appendChild(overlayStage(ctx, s, opts, scanMap, planMap));
    box.appendChild(overlayControls(ctx, s));
  } else box.appendChild(pointsPart(ctx, s, scanMap, planMap, other.kind, parts.tell));
  // What the line-up would do: said as the automatic check says it, through the card's own blocks.
  if (h.busy && !hv) box.appendChild(MUTED(ctx, t("Working…")));
  else if (hv && hv.ok === false) box.appendChild(P(ctx, SAID.said(hv), "color:#f59e0b"));
  else if (hv && hv.fit && hv.fit.how === "placed") {
    const f = hv.fit;
    box.appendChild(P(ctx, t("No size changes: the scan turns {deg}° and moves {d} to lie where {map} has it. Nothing on the plans moves.",
      { deg: f.turned_deg, d: parts.L(f.moved_m), map: other.name }), "color:#e2e8f0"));
    if (hv.already) box.appendChild(P(ctx, t("The scan already lies there."), "color:#52b788"));
    else {
      box.appendChild(row(ctx, [btn(ctx, h.busy ? t("Working…") : t("Place the scan there"), () => { if (!h.busy) apply(ctx, s, done, parts.tell); },
        { primary: true, disabled: h.busy, attrs: { "data-lineup": "apply" } }), close]));
      box.appendChild(MUTED(ctx, t("Nothing changes until you press it. A backup is taken first, and Undo puts everything back.")));
    }
  } else if (hv && hv.fit) {
    const f = hv.fit;
    box.appendChild(parts.off(f));
    if (f.hand && f.hand.why_one === "two_points") box.appendChild(MUTED(ctx, t("Two pairs give one scale both ways. Tap a third and more, spread across and down, to give each direction its own.")));
    if (Number(f.lopsided) > 0.15) box.appendChild(MUTED(ctx, t("Lined up like this, a metre would take {pct}% more of the picture one way than the other. If the plan isn't stretched, check the points.", { pct: Math.round(f.lopsided * 100) })));
    if (hv.overlay) box.appendChild(parts.drawing(planMap, hv.overlay, h.outline || "scanned"));
    if (hv.already) {
      box.appendChild(P(ctx, t("Lined up like this, the plan already has this size."), "color:#52b788"));
      // The scan may still go where he lined it up: placing it is its own act (scan_correct._placed_alone, 2026-12-29 B5).
      if (hv.placing) box.appendChild(row(ctx, [btn(ctx, h.busy ? t("Working…") : t("Place the scan there"), () => { if (!h.busy) apply(ctx, s, done, parts.tell); },
        { primary: true, disabled: h.busy, attrs: { "data-lineup": "apply" } }), close]));
    } else {
      const ol = hv.outline || {};
      if (Array.isArray(ol.options) && ol.options.length > 1) {
        box.appendChild(parts.outline(hv, h.outline, h.busy, (k) => { h.outline = k; ask(ctx, s); }, "lineup-outline-"));
      }
      for (const b of parts.moves(hv)) box.appendChild(b);
      const ready = !h.busy && (!(Array.isArray(ol.options) && ol.options.length > 1) || !!h.outline);
      box.appendChild(row(ctx, [btn(ctx, h.busy ? t("Working…") : t("Correct the plan"), () => { if (ready) apply(ctx, s, done, parts.tell); },
        { primary: true, disabled: !ready, attrs: { "data-lineup": "apply" } }), close]));
      if (!ready && !h.busy) box.appendChild(MUTED(ctx, t("Choose the room's outline first.")));
      box.appendChild(MUTED(ctx, t("Nothing changes until you press it. A backup is taken first, and Undo puts everything back.")));
    }
  } else if (h.mode === "points") box.appendChild(row(ctx, [close]));
  if (!hv || hv.ok === false || (!hv.fit && h.mode !== "points")) box.appendChild(row(ctx, [close]));
  if (h.msg) box.appendChild(P(ctx, h.msg, "color:#fbbf24"));
  return box;
}

/** The card's way in: a question's own button, or the quiet link on any correction. */
export function opener(ctx, s, pv, quiet) {
  const { el } = ctx.helpers;
  if (!Array.isArray(pv && pv.maps) || !pv.maps.length) return null;
  const go = () => { if (!s.busy) open(ctx, s, pv); };
  if (quiet) {
    const a = el("button", { class: "btn inline", "data-scanfix": "hand-open", style: "font-size:12px;background:none;border:none;color:#7dd3fc;text-decoration:underline;padding:0" }, t("Line it up by hand"));
    a.addEventListener("click", go);
    return el("div", { style: "margin:4px 0" }, [a]);
  }
  return row(ctx, [
    el("span", { style: "font-size:12px;color:#94a3b8;flex:1;min-width:200px" }, t("Or line the scan up yourself: lay it over the plan, or tap the same points on both.")),
    btn(ctx, t("Line it up by hand"), go, { attrs: { "data-scanfix": "hand-open" } })]);
}

