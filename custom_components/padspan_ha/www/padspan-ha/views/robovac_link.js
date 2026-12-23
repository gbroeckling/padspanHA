// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Linking a robot vacuum's map onto a floor that already has a plan and rooms,
// keeping the rooms (robot_contracts.md §8, RL). Mapping → Layout → Import
// from a robot vacuum mounts it (vacuum_import.js, lazily, in its open block,
// which only an administrator gets). Its words are group robot.
//
//   fitPart    under a preview read for a floor that has rooms: the robot's
//              map drawn over the floor's rooms where the suggested fit puts
//              it, with PadSpan's room names, the fit's score and the PadSpan
//              room each of the robot's rooms lands in. Not quite right: drag
//              it, nudge it or turn it a quarter (no fit found: place it by
//              hand). Then "Link the robot to this floor (keeps your rooms)".
//              Read again for a robot already linked, it says whether its map
//              has moved since (the robot made a new map), and links it again.
//   refitPart  in the block's link: how its map was lined up, and "Re-fit the
//              robot's map", which reads the map again from where the link
//              reads it, for the link's floor. The robot's card sends the
//              owner here when its map has moved (robovac_works.js refitLine,
//              panel.js ?robot=refit), and it then reads at once.
//
// The fit is only shown until the link button is pressed (Suggest a fit's
// rule). Calls only vacuum_import_commit (the block reads the preview). The
// robot's earlier map is never deleted or changed. Imports nothing but i18n.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill }));

/** The link commit's refusals this part words (ws_vacuum.ws_vacuum_import_commit with keep_rooms); floor_not_empty
 *  and no_preview show the server's own sentence. */
export const LINK_REFUSED = {
  no_fit: () => t("Read the robovac's map again for this floor first: the fit shown is for another floor, or has gone."),
  no_link: () => t("This map came from a file, so it can't link the robovac: read it from the robovac's address or camera to link it."),
};

// A robot's map that sits this far from where its link puts it has been made again (the robot's frame moved).
export const MOVED_M = 0.5;
const NUDGE_M = 0.1;           // one press of an arrow
const QUARTER = Math.PI / 2;   // one press of a turn
const DEFAULT_FLOOR = "main";  // const.py DEFAULT_FLOOR_ID

export const apply = (m, x, y) => [m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]];
const isAffine = (m) => Array.isArray(m) && m.length === 6 && m.every(Number.isFinite);

/** A point in the robot map picture's own metres (origin top-left, y down) → world metres: R(rotation)·p + origin
 *  (vacuum_import.fit_point; fabric_truth.placement_metres with shear 0). */
export function fitPoint(fit, x, y) {
  const r = Number(fit.rotation_rad) || 0, c = Math.cos(r), s = Math.sin(r);
  return [c * x - s * y + (Number(fit.origin_x_m) || 0), s * x + c * y + (Number(fit.origin_y_m) || 0)];
}

/** The candidate's robot units → picture metres (to_m), then the fit: robot units → world metres
 *  (vacuum_import.compose_fit). */
export function composeFit(m, fit) {
  const r = Number(fit.rotation_rad) || 0, c = Math.cos(r), s = Math.sin(r);
  const ox = Number(fit.origin_x_m) || 0, oy = Number(fit.origin_y_m) || 0;
  return [c * m[0] - s * m[3], c * m[1] - s * m[4], c * m[2] - s * m[5] + ox,
    s * m[0] + c * m[3], s * m[1] + c * m[4], s * m[2] + c * m[5] + oy];
}

/** a after b, both six-number affines (x' = m0 x + m1 y + m2, y' = m3 x + m4 y + m5). */
export const compose = (a, b) => [a[0] * b[0] + a[1] * b[3], a[0] * b[1] + a[1] * b[4], a[0] * b[2] + a[1] * b[5] + a[2],
  a[3] * b[0] + a[4] * b[3], a[3] * b[1] + a[4] * b[4], a[3] * b[2] + a[4] * b[5] + a[5]];

/** The affine taking three robot points to three picture points (vacuum_import._solve_affine), or null. */
function solveAffine(pairs) {
  const [[x1, y1], [x2, y2], [x3, y3]] = pairs.map(p => p[0]);
  const det = x1 * (y2 - y3) - y1 * (x2 - x3) + (x2 * y3 - x3 * y2);
  if (!(Math.abs(det) >= 1e-12)) return null;
  const out = [];
  for (const k of [0, 1]) {
    const [u1, u2, u3] = pairs.map(p => p[1][k]);
    out.push((u1 * (y2 - y3) - y1 * (u2 - u3) + (u2 * y3 - u3 * y2)) / det,
      (x1 * (u2 - u3) - u1 * (x2 - x3) + (x2 * u3 - x3 * u2)) / det,
      (x1 * (y2 * u3 - y3 * u2) - y1 * (x2 * u3 - x3 * u2) + u1 * (x2 * y3 - x3 * y2)) / det);
  }
  return out;
}

/** A map camera's picture pixels → world metres, for its picture under the floor's rooms (the robot card's map,
 *  robovac_own.js): its calibration_points now (robot units → pixels, the first three readable, as
 *  vacuum_import._cal_pairs) turned round, then the link's to_m (robot units → world metres). null when they can't
 *  say (no points, a map not loaded yet: every point on one pixel). */
export function cameraToWorld(toM, cal) {
  if (!isAffine(toM) || !Array.isArray(cal)) return null;
  const xy = (d) => (d && typeof d === "object" ? [Number(d.x), Number(d.y)] : [NaN, NaN]);
  const pairs = cal.map(p => [xy(p && p.vacuum), xy(p && p.map)]).filter(p => p.flat().every(Number.isFinite)).slice(0, 3);
  if (pairs.length < 3) return null;
  const toPx = solveAffine(pairs), back = toPx && invert(toPx);
  return back ? compose(toM, back) : null;
}

function invert(m) {
  const det = m[0] * m[4] - m[1] * m[3];
  if (!(Math.abs(det) >= 1e-12)) return null;
  const a = m[4] / det, b = -m[1] / det, d = -m[3] / det, e = m[0] / det;
  return [a, b, -(a * m[2] + b * m[5]), d, e, -(d * m[2] + e * m[5])];
}

/** How far apart, in metres, the robot's link and this placement put the same spots of the robot's map (its corners
 *  and middle): more than MOVED_M once the robot has made a new map in another frame. null when the two can't be
 *  compared (another robot's map, another kind of link, no numbers). */
export function linkMoved(link, cand, place) {
  const read = (cand && cand.read) || {};
  if (!link || !place || !read.ref || link.ref !== read.ref || (link.format || "") !== (read.format || "")) return null;
  if (!isAffine(link.to_m) || !isAffine(cand.to_m)) return null;
  const back = invert(cand.to_m);
  if (!back) return null;
  let worst = 0;
  for (const [fx, fy] of [[0, 0], [1, 0], [0, 1], [1, 1], [0.5, 0.5]]) {
    const X = fx * (Number(cand.scale_x_m) || 0), Y = fy * (Number(cand.scale_y_m) || 0);
    const r = apply(back, X, Y), was = apply(link.to_m, r[0], r[1]), now = fitPoint(place, X, Y);
    worst = Math.max(worst, Math.hypot(was[0] - now[0], was[1] - now[1]));
  }
  return worst;
}

/** The floor's rooms from the model (FabricStore.rooms_flat): [{name, poly: [[x, y], ...]} | {name, circle: [cx, cy, r]}]. */
const floorRooms = (ctx, floorId) => roomShapes(ctx.state.model && ctx.state.model.room_geometry_m, floorId);

/** A floor's rooms from room geometry ({name: {floor_id, type, points_m | cx_m, cy_m, r_m}}), as the drawing takes them;
 *  also the robot card's map (robovac_own.js, the status's floor_map). */
export function roomShapes(geo, floorId) {
  geo = geo || {};
  const out = [];
  for (const [name, g] of Object.entries(geo)) {
    if (!g || typeof g !== "object" || String(g.floor_id || DEFAULT_FLOOR) !== floorId) continue;
    if (g.type === "circle" && [g.cx_m, g.cy_m, g.r_m].every(Number.isFinite)) out.push({ name, circle: [g.cx_m, g.cy_m, g.r_m] });
    else if (Array.isArray(g.points_m) && g.points_m.length >= 3) out.push({ name, poly: g.points_m.map(p => [Number(p[0]), Number(p[1])]) });
  }
  return out;
}

const centre = (pts) => [pts.reduce((a, p) => a + p[0], 0) / pts.length, pts.reduce((a, p) => a + p[1], 0) / pts.length];

function inside(r, x, y) {
  if (r.circle) return Math.hypot(x - r.circle[0], y - r.circle[1]) <= r.circle[2];
  let on = false;
  for (let i = 0, j = r.poly.length - 1; i < r.poly.length; j = i++) {
    const [xi, yi] = r.poly[i], [xj, yj] = r.poly[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) on = !on;
  }
  return on;
}

/** The PadSpan room a world point lands in, the first that holds it (subzones.room_at), or "". */
const roomAt = (rooms, [x, y]) => (rooms.find(r => inside(r, x, y)) || {}).name || "";

/** Each robot room's PadSpan room where `place` puts it: the server's own list for the fit it suggested, worked out
 *  here the same way (each room's centre) once the map is moved by hand. */
function matchesFor(rooms, cand, place, adjusted) {
  if (!adjusted && Array.isArray(cand.fit && cand.fit.matches)) return cand.fit.matches;
  return (cand.rooms || []).filter(r => Array.isArray(r.points_m) && r.points_m.length)
    .map(r => { const [x, y] = centre(r.points_m); return { robot_name: r.name, room: roomAt(rooms, fitPoint(place, x, y)) }; });
}

const core = (f) => ({ origin_x_m: Number(f.origin_x_m) || 0, origin_y_m: Number(f.origin_y_m) || 0, rotation_rad: Number(f.rotation_rad) || 0 });

/** A quarter turn about the middle of the robot's map (dir -1 left, +1 right), so it turns where it lies. */
function turned(place, cand, dir) {
  const mx = (Number(cand.scale_x_m) || 0) / 2, my = (Number(cand.scale_y_m) || 0) / 2;
  const mid = fitPoint(place, mx, my);
  let rot = place.rotation_rad + dir * QUARTER;
  rot = Math.atan2(Math.sin(rot), Math.cos(rot));
  const k = fitPoint({ rotation_rad: rot }, mx, my);
  return { origin_x_m: mid[0] - k[0], origin_y_m: mid[1] - k[1], rotation_rad: rot };
}

function extent(rooms, cand, place, extra) {
  const pts = [...(extra || [])];
  for (const r of rooms) {
    if (r.circle) pts.push([r.circle[0] - r.circle[2], r.circle[1] - r.circle[2]], [r.circle[0] + r.circle[2], r.circle[1] + r.circle[2]]);
    else pts.push(...r.poly);
  }
  if (place) {
    const w = Number(cand.scale_x_m) || 0, h = Number(cand.scale_y_m) || 0;
    for (const [x, y] of [[0, 0], [w, 0], [0, h], [w, h]]) pts.push(fitPoint(place, x, y));
  }
  if (!pts.length) return null;
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** No fit found: the robot's map, unturned, over the middle of the floor's rooms, to be dragged into place. */
function startPlace(rooms, cand) {
  const b = extent(rooms, cand, null);
  const cx = b ? (b[0] + b[2]) / 2 : 0, cy = b ? (b[1] + b[3]) / 2 : 0;
  return { origin_x_m: cx - (Number(cand.scale_x_m) || 0) / 2, origin_y_m: cy - (Number(cand.scale_y_m) || 0) / 2, rotation_rad: 0 };
}

// Text inside the drawing's markup (not the panel's ctx.helpers.esc: this module draws without the view context).
export const xml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const q = (v) => String(Math.round(v * 1000) / 1000);
const shape = (r, attrs) => (r.circle
  ? `<circle cx="${q(r.circle[0])}" cy="${q(r.circle[1])}" r="${q(r.circle[2])}" ${attrs}/>`
  : `<polygon points="${r.poly.map(p => `${q(p[0])},${q(p[1])}`).join(" ")}" ${attrs}/>`);
const placeAttr = (p) => `translate(${q(p.origin_x_m)} ${q(p.origin_y_m)}) rotate(${q((p.rotation_rad * 180) / Math.PI)})`;

/** A floor's drawing, in world metres (x right, y down, as the plans): its rooms, `middle(u)` over them (u: a hundredth
 *  of the drawing), and PadSpan's room names on top, `label` u high. Also the robot card's map (robovac_own.js), and
 *  Calibration's and Settings' floors (radio_verifier.js, calibration.js, settings.js: smaller names, many rooms). */
export function houseSvg(rooms, vb, middle, label = 3) {
  const [x0, y0, w, h] = vb, u = Math.max(w, h) / 100;
  const out = [`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${q(x0)} ${q(y0)} ${q(w)} ${q(h)}" preserveAspectRatio="xMidYMid meet" style="width:100%;height:100%;display:block">`];
  for (const r of rooms) out.push(shape(r, `fill="rgba(82,183,136,0.12)" stroke="#52b788" stroke-width="${q(u * 0.35)}"`));
  if (middle) out.push(middle(u));
  for (const r of rooms) {
    const [x, y] = r.circle ? r.circle : centre(r.poly);
    out.push(`<text x="${q(x)}" y="${q(y)}" font-size="${q(u * label)}" text-anchor="middle" dominant-baseline="middle" fill="#e2e8f0" stroke="#0a140e" stroke-width="${q(u * label * 0.2)}" paint-order="stroke" font-family="Inter,system-ui,sans-serif">${xml(r.name)}</text>`);
  }
  out.push("</svg>");
  return out.join("");
}

/** A houseSvg drawing's box fitted to the window instead of filling its card: as wide as its column, but never taller
 *  than most of the screen, so a tall floor stays whole; never under 360 px wide (or the card's width), so a tap stays
 *  precise on a short window: the page scrolls instead. Only the box's size changes, never its shape. vbH: the
 *  drawing's height when 100 wide; border: the box's own border in px. Calibration's floors, Settings' Scanner Map. */
export function fitToWindow(box, vbH, border) {
  box.style.width = `min(100% - ${border * 2}px, max(max(100vh - 140px, 320px) * ${100 / vbH}, 360px))`;
  box.style.marginInline = "auto";
}

/** Where a press at (px, py) on the screen lands on a houseSvg drawing, in its metres: box is the svg's on-screen
 *  rectangle (getBoundingClientRect), vb its viewBox, fitted in whole and centred (xMidYMid meet). Null for no box.
 *  Calibration's floor drawings take a tap with it (radio_verifier.js, calibration.js). */
export function tapMetres(box, vb, px, py) {
  const k = Math.min(box.width / vb[2], box.height / vb[3]);
  if (!(k > 0)) return null;
  return [vb[0] + (px - box.left - (box.width - vb[2] * k) / 2) / k, vb[1] + (py - box.top - (box.height - vb[3] * k) / 2) / k];
}

// ── the robot's map from its own data (the owner, 2026-11-30: "why on earth would you cover over so much of the map
// with this junk") ──
// Tasshack's dreame_vacuum serves the map behind its picture as data (camera.py CameraDataView,
// /api/camera_map_data_proxy/<camera>): each room's pixels and the walls' as runs on its grid. Drawn here, the map
// has its floor and walls only: none of the picture's room bubbles, icons, numbers or furniture. A camera that serves
// no such data keeps its picture.

/** The robot's map data for its camera, or null where the camera serves none (another integration, an older one). */
export async function readMapData(hass, cam) {
  if (!hass || typeof hass.fetchWithAuth !== "function" || !cam) return null;
  try {
    const r = await hass.fetchWithAuth(`/api/camera_map_data_proxy/${encodeURIComponent(cam)}`);
    return r && r.ok ? parseMapData(await r.json()) : null;
  } catch (_) {
    return null;
  }
}

const b64 = (s) => { try { return decodeURIComponent(escape(atob(String(s || "")))); } catch (_) { return ""; } };
const pair = (p) => (Array.isArray(p) && Number.isFinite(Number(p[0])) && Number.isFinite(Number(p[1])) ? [Number(p[0]), Number(p[1])] : null);
export const WALLS = "255";
export const CARPET = "512";

/** Its answer as {left, top, grid, w, h, layers: {id: [x, y, n, ...]}, names: [{x, y, name}], dock, robot, doors:
 *  [[x0, y0, x1, y1]] (the passages it found between two of its rooms, a doorway's or a whole opening's width)}
 *  (robot units), or null when it is not map data (dreame_map.py get_data: size is [left, top, ., ., width, height, grid]). */
export function parseMapData(d) {
  const sz = d && Array.isArray(d.size) ? d.size.slice(0, 7).map(Number) : null;
  if (!sz || !d.data || typeof d.data !== "object") return null;
  const [left, top, , , w, h, grid] = sz;
  if (![left, top, w, h, grid].every(Number.isFinite) || grid <= 0 || w <= 0 || h <= 0) return null;
  const layers = {};
  for (const [k, v] of Object.entries(d.data)) if (Array.isArray(v) && v.length && v.length % 3 === 0) layers[k] = v;
  if (!Object.keys(layers).some(k => k !== WALLS && k !== CARPET)) return null;
  const names = (Array.isArray(d.segments) ? d.segments : [])
    .map(s => ({ x: Number(s[1]), y: Number(s[2]), name: b64(s[4]) }))
    .filter(n => Number.isFinite(n.x) && Number.isFinite(n.y) && n.name);
  const doors = (Array.isArray(d.doors) ? d.doors : []).map(x => (Array.isArray(x) ? x.slice(0, 4).map(Number) : []))
    .filter(x => x.length === 4 && x.every(Number.isFinite));
  return { left, top, grid, w, h, layers, names, dock: pair(d.charger_position), robot: pair(d.robot_position), doors };
}

/** A grid pixel (x, y) in robot units, x right and y up (checked on the owner's robot, 2026-11-30: 92 % of its rooms'
 *  pixels land on its own picture this way, 75 % with y down). */
export const gridToRobot = (md) => [md.grid, 0, md.left + md.grid / 2, 0, md.grid, md.top + md.grid / 2];
/** An affine as SVG's matrix(), at full precision (a metre a pixel is small: 3 decimals would move a far corner). */
export const svgMatrix = (m) => `matrix(${[m[0], m[3], m[1], m[4], m[2], m[5]].map(v => String(Number(v.toPrecision(9)))).join(" ")})`;
/** Runs as one path in grid pixels, each a one-pixel-high strip. */
export function runsPath(runs) {
  const out = [];
  for (let i = 0; i + 2 < runs.length; i += 3) out.push(`M${runs[i]} ${runs[i + 1]}h${runs[i + 2]}v1h${-runs[i + 2]}z`);
  return out.join("");
}
// Its rooms' soft fills (the card's dark green ground), and the walls over them.
const ROOM_FILLS = ["rgba(94,234,212,0.28)", "rgba(147,197,253,0.28)", "rgba(252,211,77,0.24)", "rgba(196,181,253,0.28)",
  "rgba(134,239,172,0.26)", "rgba(253,164,175,0.24)", "rgba(125,211,252,0.26)", "rgba(253,186,116,0.24)"];

/** Its floor and walls as SVG in grid pixels: each room in a soft colour (one colour where `plain`: under the house's
 *  own rooms), the walls on top; never a name, icon or number. */
export function mapDataSvg(md, plain) {
  const out = [];
  let i = 0;
  for (const [k, runs] of Object.entries(md.layers)) {
    if (k === WALLS || k === CARPET) continue;
    const fill = plain ? "rgba(147,197,253,0.30)" : ROOM_FILLS[i++ % ROOM_FILLS.length];
    out.push(`<path data-room="${xml(k)}" d="${runsPath(runs)}" fill="${fill}" shape-rendering="crispEdges"/>`);
  }
  if (md.layers[WALLS]) out.push(`<path data-walls="1" d="${runsPath(md.layers[WALLS])}" fill="#94a3b8" shape-rendering="crispEdges"/>`);
  return out.join("");
}

/** The drawing: the floor's rooms, the robot's map (its own data where its camera serves it, else its picture) with
 *  its own rooms and dock where `place` puts it, and PadSpan's room names on top. */
const svg = (rooms, cand, place, vb, md) => houseSvg(rooms, vb, (u) => {
  const out = [`<g data-robot-map="1" transform="${placeAttr(place)}">`];
  if (md && Array.isArray(cand.to_m) && cand.to_m.length === 6) out.push(`<g data-robot-map-data="1" transform="${svgMatrix(compose(cand.to_m, gridToRobot(md)))}">${mapDataSvg(md, true)}</g>`);
  else if (cand.png_base64) out.push(`<image href="data:image/png;base64,${xml(cand.png_base64)}" x="0" y="0" width="${q(Number(cand.scale_x_m) || 0)}" height="${q(Number(cand.scale_y_m) || 0)}" opacity="0.6" preserveAspectRatio="none"/>`);
  for (const r of cand.rooms || []) {
    if (Array.isArray(r.points_m) && r.points_m.length >= 3) out.push(shape({ poly: r.points_m }, `fill="none" stroke="#5eead4" stroke-width="${q(u * 0.3)}" stroke-dasharray="${q(u)} ${q(u * 0.7)}"`));
  }
  const d = cand.dock;
  if (d && Number.isFinite(d.x_m) && Number.isFinite(d.y_m)) out.push(`<circle data-dock="1" cx="${q(d.x_m)}" cy="${q(d.y_m)}" r="${q(u * 1.2)}" fill="#fbbf24" stroke="#0a140e" stroke-width="${q(u * 0.3)}"/>`);
  out.push("</g>");
  return out.join("");
});

/** The drawing's frame around the rooms, the robot's map where `place` puts it (none without), and `extra` points. */
export function viewBox(rooms, cand, place, extra) {
  const b = extent(rooms, cand, place, extra) || [0, 0, 1, 1];
  const w = Math.max(b[2] - b[0], 1), h = Math.max(b[3] - b[1], 1), pad = Math.max(w, h) * 0.04 + 0.3;
  return [b[0] - pad, b[1] - pad, w + 2 * pad, h + 2 * pad];
}

const isAdmin = (ctx) => !!(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === true);
const linkOf = (ctx) => (ctx.state._vacuumImport && ctx.state._vacuumImport.status && ctx.state._vacuumImport.status.link) || null;

/**
 * Under the Mapping block's preview, read for a floor that already has rooms (vacuum_import_preview floor_id:
 * floor.empty false). ctx: the panel's view context; box: where it draws (again on every redraw of the Rooms card:
 * its state is ctx.state._robotLink, kept while the preview is the same); preview: the answer (robot_contracts.md
 * §4.1, fixtures preview_fit*.json); floorId: the floor it was read for; done(answer): after the link is made (the
 * block reads its maps, the model and its status again); nameOf(): the name typed for the new map.
 */
export function fitPart(ctx, box, preview, floorId, done, nameOf) {
  if (!isAdmin(ctx) || !preview) return;
  let F = ctx.state._robotLink;
  if (!F || F.pv !== preview) F = ctx.state._robotLink = { pv: preview, adj: null, busy: false, drag: null, vb: null };
  F.box = box;
  F.args = { floorId: floorId || DEFAULT_FLOOR, done, nameOf };
  draw(ctx, F);
}

function draw(ctx, F) {
  const { el } = ctx.helpers;
  const box = F.box, p = F.pv, floorId = F.args.floorId;
  while (box.firstChild) box.removeChild(box.firstChild);
  box.setAttribute("data-robovac", "fit");
  const muted = (text) => el("div", { class: "muted", style: "font-size:11px" }, text);
  const row = (kids) => el("div", { style: "display:flex;gap:6px;align-items:center;flex-wrap:wrap" }, kids);
  const btn = (text, onclick, extra = {}) => el("button", { class: "btn inline", ...extra, onclick }, text);
  box.appendChild(el("b", { style: "font-size:12px" }, t("Line it up with this floor's rooms")));
  box.appendChild(muted(t("This floor already has a plan and rooms. PadSpan lines the robovac's map up with them and keeps your rooms as they are.")));
  const fit = p.fit || null, rooms = floorRooms(ctx, floorId);
  // A pasted map file never links (fit.linkable false; with no fit, its read is empty), so it can't be placed either.
  const linkable = fit ? fit.linkable !== false : !!(p.read && p.read.read);
  const place = F.adj || (fit && core(fit));
  if (!place) {
    const needs = p.fit_needs || {}, mine = (p.rooms || []).length;
    // A robot map with rooms of its own is lined up by them; one with none (an unsaved map) by the floor it covers.
    box.appendChild(muted(mine
      ? t("No fit to suggest: it needs two or more rooms on the robovac's map ({robot} here) and three or more on this floor ({floor} here), and one clear best place. Add the map picture only and line it up in Mapping → Line up floors.",
        { robot: needs.robot_rooms ?? mine, floor: needs.floor_rooms ?? rooms.length })
      : t("No fit to suggest: the robovac's map has no rooms, and the floor it covers did not line up with this floor's rooms ({floor} here) in one clear place. Add the map picture only and line it up in Mapping → Line up floors.",
        { floor: needs.floor_rooms ?? rooms.length })));
    if (linkable) box.appendChild(row([el("span", { class: "muted", style: "font-size:11px" }, t("To link the robovac anyway, place its map by hand:")),
      btn(t("Place it by hand"), () => { F.adj = startPlace(rooms, p); draw(ctx, F); }, { "data-robovac": "fit-by-hand" })]));
    else box.appendChild(muted(t("This map came from a file, so it can't link the robovac: read it from the robovac's address or camera to link it.")));
    return;
  }

  // ── the robot's map over the floor's rooms ──
  const wrap = el("div", { "data-robovac": "fit-map", role: "img", "aria-label": t("The robovac's map over this floor's rooms"),
    style: "width:100%;max-width:520px;height:280px;border-radius:6px;background:#0a140e;border:1px solid rgba(120,190,155,.18)" });
  box.appendChild(wrap);
  // The robot's map from its own data where its camera serves it (its live camera's link, in its millimetres): read
  // once for this preview, then drawn again; until then, or without it, its picture. An image entity (Roborock Custom
  // Map's) serves none, so it is never asked (robovac_own.js does the same).
  if (F.md === undefined) {
    F.md = null;
    const rd = p.read || {};
    if (rd.ref && rd.format === "attrs" && String(rd.read || "").startsWith("camera") && String(rd.ref).startsWith("camera.")) {
      readMapData(ctx.hass, rd.ref).then((md) => { if (md && ctx.state._robotLink === F) { F.md = md; draw(ctx, F); } });
    }
  }
  if (!F.drag) F.vb = viewBox(rooms, p, place);
  wrap.innerHTML = svg(rooms, p, place, F.vb, F.md);

  // ── how sure, and where each of the robot's rooms lands ──
  if (F.adj) box.appendChild(muted(t("Placed by hand: check the robovac's map against your rooms, then link it.")));
  else box.appendChild(muted(t("Suggested fit (score {score} %): check the robovac's map against your rooms, then link it.",
    { score: Math.round((Number(fit.score) || 0) * 100) })));
  const link = linkOf(ctx);
  // Read again for the robot already linked: has its map moved since (a new map, in a new frame)?
  const moved = !F.adj ? linkMoved(link, p, place) : null;
  if (moved !== null) box.appendChild(el("div", { "data-robovac": moved > MOVED_M ? "fit-moved" : "fit-same",
    style: `font-size:12px;${moved > MOVED_M ? "color:#fbbf24" : ""}` }, moved > MOVED_M
    ? t("Its map has moved up to {m} m since it was linked: the robovac made a new map. Link it again so its place and runs land right.", { m: moved.toFixed(1) })
    : t("Its map still sits where it was linked (within {m} m): nothing has moved.", { m: Math.max(moved, 0.1).toFixed(1) })));
  for (const m of matchesFor(rooms, p, place, !!F.adj)) {
    box.appendChild(el("div", { style: "font-size:12px", "data-match": String(m.robot_name || "") },
      t("{robot} → {room}", { robot: m.robot_name || "?", room: m.room || t("(between rooms)") })));
  }
  if (!linkable) {
    box.appendChild(muted(t("This map came from a file, so it can't link the robovac: read it from the robovac's address or camera to link it.")));
    return;
  }

  // ── adjust: drag it, nudge it, turn it a quarter ──
  const set = (next) => { F.adj = next; draw(ctx, F); };
  const by = (dx, dy) => () => set({ ...place, origin_x_m: place.origin_x_m + dx, origin_y_m: place.origin_y_m + dy });
  const arrow = (text, words, fn) => btn(text, fn, { title: words, "aria-label": words });
  box.appendChild(muted(t("Not quite right? Drag the robovac's map, or nudge and turn it here.")));
  box.appendChild(row([
    arrow("⟲", t("Turn it a quarter left"), () => set(turned(place, p, -1))),
    arrow("⟳", t("Turn it a quarter right"), () => set(turned(place, p, 1))),
    arrow("←", t("Move it left"), by(-NUDGE_M, 0)), arrow("↑", t("Move it up"), by(0, -NUDGE_M)),
    arrow("↓", t("Move it down"), by(0, NUDGE_M)), arrow("→", t("Move it right"), by(NUDGE_M, 0)),
    F.adj && fit ? btn(t("Back to the suggested fit"), () => set(null), { "data-robovac": "fit-reset" }) : null,
  ]));
  wrap.style.cursor = "grab";
  wrap.style.touchAction = "none";
  wrap.addEventListener("pointerdown", (e) => {
    const r = wrap.getBoundingClientRect(), [, , w, h] = F.vb;
    // Metres per screen pixel: the drawing keeps its proportions inside the box (xMidYMid meet).
    F.drag = { x: e.clientX, y: e.clientY, k: Math.max(w / (r.width || 1), h / (r.height || 1)), from: { ...place } };
    try { wrap.setPointerCapture(e.pointerId); } catch (_) { /* a pointer the page lost */ }
    if (e.preventDefault) e.preventDefault();
  });
  wrap.addEventListener("pointermove", (e) => {
    const d = F.drag;
    if (!d) return;
    F.adj = { ...d.from, origin_x_m: d.from.origin_x_m + (e.clientX - d.x) * d.k, origin_y_m: d.from.origin_y_m + (e.clientY - d.y) * d.k };
    // Only the robot's map moves while dragging (the drawing keeps its frame, so it follows the pointer).
    const g = wrap.querySelector("[data-robot-map]");
    if (g) g.setAttribute("transform", placeAttr(F.adj));
    else wrap.innerHTML = svg(rooms, p, F.adj, F.vb, F.md);
  });
  const end = () => { if (!F.drag) return; F.drag = null; draw(ctx, F); };
  wrap.addEventListener("pointerup", end);
  wrap.addEventListener("pointercancel", end);

  // ── link it ──
  box.appendChild(row([el("button", { class: "btn inline primary", "data-robovac": "fit-link", disabled: F.busy ? "" : null,
    onclick: () => commit(ctx, F) },
  link ? t("Link it again (keeps your rooms)") : t("Link the robovac to this floor (keeps your rooms)"))]));
}

async function commit(ctx, F) {
  if (F.busy) return;
  F.busy = true;
  draw(ctx, F);
  const { floorId, done, nameOf } = F.args;
  const args = { floor_id: floorId, keep_rooms: true };
  const name = typeof nameOf === "function" ? String(nameOf() || "").trim() : "";
  if (name) args.name = name;
  // Moved by hand: the placement shown is the one written (the commit otherwise writes the fit it suggested).
  if (F.adj) args.fit = { origin_x_m: Math.round(F.adj.origin_x_m * 1000) / 1000, origin_y_m: Math.round(F.adj.origin_y_m * 1000) / 1000,
    rotation_rad: Math.round(F.adj.rotation_rad * 1e6) / 1e6 };
  let r;
  try { r = await ctx.actions.wsCall("padspan_ha/vacuum_import_commit", args); } catch (err) {
    F.busy = false;
    const code = err && err.code;
    ctx.toast(LINK_REFUSED[code] ? LINK_REFUSED[code]() : ctx.helpers.errorText(err), true);
    draw(ctx, F);
    return;
  }
  F.busy = false;
  if (ctx.state._robotLink === F) ctx.state._robotLink = null;
  ctx.toast(t("Linked: the robovac's map is lined up with this floor. Your rooms were kept.")
    + (r && r.relinked ? " " + t("The robovac's earlier map stays on this floor's plans: remove it in Mapping when you no longer need it.") : ""));
  if (typeof done === "function") await done(r);
}

/** Where the link reads the robot's map, as the preview's arguments: its address or its map camera. */
function source(link) {
  const ref = typeof link.ref === "string" ? link.ref.trim() : "";
  if (!ref) return null;
  if (link.read === "url") return { url: ref };
  if (link.read === "camera_png" || link.read === "camera_attrs") return { entity_id: ref };
  return null;
}

/**
 * In the Mapping block's link (vacuum_status's link, whole): how the robot's map was lined up, and "Re-fit the
 * robot's map", which reads it again for the link's floor (the block's own reader, run). Asked for by the robot's
 * card (ctx.state._vacuumImport.refit), it reads at once.
 */
export function refitPart(ctx, box, link, run) {
  if (!isAdmin(ctx) || !link) return;
  const { el } = ctx.helpers;
  const st = ctx.state._vacuumImport || {};
  const floor = String(link.floor_id || DEFAULT_FLOOR);
  const floorName = (((ctx.state.model && ctx.state.model.floors) || []).find(f => f && f.id === floor) || {}).name || floor;
  box.setAttribute("data-robovac", "refit");
  if (link.kept_rooms) {
    const score = link.fit && Number.isFinite(link.fit.score) ? Math.round(link.fit.score * 100) : null;
    box.appendChild(el("div", { class: "muted", style: "font-size:11px" }, score === null
      ? t("Lined up with the rooms of {floor} by hand.", { floor: floorName })
      : t("Lined up with the rooms of {floor}, score {score} %.", { floor: floorName, score })));
  }
  const src = source(link);
  if (!src || typeof run !== "function") return;
  const go = () => run({ ...src, floor_id: floor });
  box.appendChild(el("div", { style: "display:flex;gap:6px;align-items:center;flex-wrap:wrap" }, [
    el("button", { class: "btn inline" + (st.refit ? " primary" : ""), "data-robovac": "refit-read", onclick: () => { if (!st.busy) go(); } },
      t("Re-fit the robovac's map")),
    el("span", { class: "muted", style: "font-size:11px" }, t("If the robovac made a new map, read it again and line it up with its floor; your rooms stay.")),
  ]));
  if (st.refit) { st.refit = false; go(); }
}
