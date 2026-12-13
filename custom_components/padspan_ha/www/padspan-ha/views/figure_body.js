// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The lifelike figure's shapes and its walk (the owner, 2026-12-12: "the move
// people are still not quality enough ... including the heads, no half
// measures"). The builders (live_aboard_furniture.js drawPerson) put these
// together; nothing here knows a house, a person or a colour.
//
//   loftGeo    a smooth skin over cross-sections: a trunk, a limb, a shoe, a
//              sleeve. Each section is an oval that can be fuller in front
//              than behind, squarer or rounder, and off its axis, so a chest
//              is not a cylinder and a calf has its bulge.
//   headGeo    a sculpted head: a skull that narrows to a jaw and a chin, a
//              brow, eye sockets, a nose, cheekbones and a mouth, with the
//              face's picture laid on its front (faceCanvas).
//   hairGeo    hair as a shell over the scalp from its hairline up, with what
//              the cut adds (a fall of long hair, a bun, a ponytail, curls).
//   earGeo     an ear.
//   faceCanvas the face painted on a canvas: eyes, brows, the shading of a
//              nose, a mouth, a beard. Drawn here, never from a picture file,
//              and never anybody's likeness.
//   gaitPose   the walk: where each ankle is for a point in the stride (a foot
//              on the floor stays where it was put while the body passes over
//              it, then lifts and swings through), the hip and knee that put
//              it there, the heel's rise before the toe leaves, and how the
//              hips, the trunk, the head and the arms move with it.
//
// Sizes are metres unless a function says otherwise; y is up, +z the front.

const TAU = Math.PI * 2;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const mix = (a, b, t) => a + (b - a) * t;
const smooth = (t) => { const u = clamp(t, 0, 1); return u * u * (3 - 2 * u); };
const gauss = (x, y, a, b) => Math.exp(-(x * x) / (a * a) - (y * y) / (b * b));
const spow = (v, e) => Math.sign(v) * Math.abs(v) ** e;

/** A value between rows of a table by its first column (Catmull-Rom: smooth through every row). */
function tableAt(rows, t){
  let i = 0;
  while (i < rows.length - 2 && rows[i + 1][0] < t) i++;
  const A = rows[Math.max(0, i - 1)], B = rows[i], C = rows[i + 1], D = rows[Math.min(rows.length - 1, i + 2)];
  const span = C[0] - B[0] || 1e-9, u = clamp((t - B[0]) / span, 0, 1);
  return B.map((b, k) => {
    if (k === 0) return t;
    const m1 = (C[k] - A[k]) / (C[0] - A[0] || 1e-9) * span, m2 = (D[k] - B[k]) / (D[0] - B[0] || 1e-9) * span;
    const u2 = u * u, u3 = u2 * u;
    return (2 * u3 - 3 * u2 + 1) * b + (u3 - 2 * u2 + u) * m1 + (-2 * u3 + 3 * u2) * C[k] + (u3 - u2) * m2;
  });
}

/** A grid of points as one smooth surface: rows × cols of [x, y, z] (and optional uv), wrapped round when `closed`. */
function gridGeo(THREE, pts, closed, uvs = null, flip = false){
  const rows = pts.length, cols = pts[0].length, pos = [], uv = [], idx = [];
  for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
    const p = pts[j][i];
    pos.push(p[0], p[1], p[2]);
    const q = uvs ? uvs[j][i] : [i / (closed ? cols : cols - 1), j / (rows - 1)];
    uv.push(q[0], q[1]);
  }
  const w = closed ? cols : cols - 1;
  for (let j = 0; j < rows - 1; j++) for (let i = 0; i < w; i++) {
    const a = j * cols + i, b = j * cols + (i + 1) % cols, c = (j + 1) * cols + (i + 1) % cols, d = (j + 1) * cols + i;
    if (flip) idx.push(a, b, c, a, c, d); else idx.push(a, c, b, a, d, c);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  g.computeVertexNormals();
  // Where a surface pinches (a tip, a thin edge), a corner's smoothed normal can end up facing against its own face,
  // and that face would be lit from behind: such a face's corners take the face's own normal.
  const P = g.attributes.position, Nn = g.attributes.normal, e1 = new THREE.Vector3(), e2 = new THREE.Vector3(), fn = new THREE.Vector3(), a = new THREE.Vector3();
  // (A corner so changed can turn a neighbour's: a few rounds, until none is left.)
  for (let round = 0, changed = true; changed && round < 6; round++) {
    changed = false;
    for (let i = 0; i < idx.length; i += 3) {
      const ia = idx[i], ib = idx[i + 1], ic = idx[i + 2];
      a.fromBufferAttribute(P, ia); e1.fromBufferAttribute(P, ib).sub(a); e2.fromBufferAttribute(P, ic).sub(a);
      fn.crossVectors(e1, e2);
      if (fn.lengthSq() < 1e-24) continue;
      fn.normalize();
      const d = fn.x * (Nn.getX(ia) + Nn.getX(ib) + Nn.getX(ic)) + fn.y * (Nn.getY(ia) + Nn.getY(ib) + Nn.getY(ic)) + fn.z * (Nn.getZ(ia) + Nn.getZ(ib) + Nn.getZ(ic));
      if (d <= 0.05) { for (const k of [ia, ib, ic]) Nn.setXYZ(k, fn.x, fn.y, fn.z); changed = true; }
    }
  }
  return g;
}

/**
 * A skin over cross-sections. sections: [[t, rx, rz, cx = 0, cz = 0, front = 1]],
 * t along the axis (y, bottom to top, unless o.axis is "z": then t runs back to
 * front and rz is the height, the section standing on y = cz − rz ... cz + rz):
 * rx half the width, rz half the depth, the centre off the axis by (cx, cz),
 * the front half `front` times as deep as the back. o: {n: sides round, rings:
 * sections drawn between the first and the last (smooth through each given
 * one), sq: 2 an oval, more squarer, caps: close the ends with a rounded tip,
 * floor: with axis "z", nothing goes under this y (a sole is flat), flat: faces lit as they lie (a thin, flat thing)}.
 */
export function loftGeo(THREE, sections, o = {}){
  const n = Math.max(5, o.n || 10), rings = Math.max(sections.length, o.rings || sections.length * 2), e = 2 / (o.sq || 2);
  const rows = [], t0 = sections[0][0], t1 = sections[sections.length - 1][0];
  const full = sections.map(s => [s[0], s[1], s[2], s[3] || 0, s[4] || 0, s[5] === undefined ? 1 : s[5]]);
  const ring = (t, k = 1) => {
    const [, rx, rz, cx, cz, front] = tableAt(full, t), row = [];
    for (let i = 0; i < n; i++) {
      const a = i / n * TAU, s = Math.sin(a), c = Math.cos(a);
      const x = cx + Math.max(rx, 0) * k * spow(s, e), d = Math.max(rz, 0) * k * spow(c, e) * (c > 0 ? front : 1);
      if (o.axis === "z") row.push([x, Math.max(o.floor === undefined ? -Infinity : o.floor, cz + d), t]);
      else row.push([x, t, cz + d]);
    }
    return row;
  };
  // A closed end: the last section drawn again smaller and a little further on, to a point.
  const cap = (t, dir) => {
    const [, rx, rz] = tableAt(full, t), r = Math.min(rx, rz);
    return [[0.74, 0.28], [0.40, 0.5], [0.02, 0.6]].map(([k, d]) => ring(t, k).map(p => (o.axis === "z" ? [p[0], p[1], t + dir * r * d] : [p[0], t + dir * r * d, p[2]])));
  };
  const caps = o.caps === undefined ? 3 : o.caps;
  if (caps & 1) rows.push(...cap(t0, -1).reverse());
  for (let j = 0; j < rings; j++) rows.push(ring(mix(t0, t1, j / (rings - 1))));
  if (caps & 2) rows.push(...cap(t1, 1));
  const g = gridGeo(THREE, rows, true, null, o.axis !== "z");
  if (!o.flat) return g;
  // A thin, flat thing (a cap's peak, a sole): each face lit as it lies, its edge a crease.
  const f = g.toNonIndexed();
  g.dispose();
  f.computeVertexNormals();
  return f;
}

// ── the head ────────────────────────────────────────────────────────────────
// In units of hr (about half the head's height), the eyes on y = 0: each row
// is [y, half width, front, back] of the skull at that height. It narrows
// from the cheekbones to the jaw and tucks the chin back into the throat.
const SKULL = [
  [-1.10, 0.14, 0.46, -0.04], [-1.02, 0.30, 0.66, -0.14], [-0.90, 0.42, 0.75, -0.24], [-0.72, 0.52, 0.80, -0.38],
  [-0.50, 0.61, 0.81, -0.56], [-0.25, 0.70, 0.80, -0.74], [0.00, 0.75, 0.80, -0.86], [0.28, 0.77, 0.82, -0.93],
  [0.55, 0.73, 0.79, -0.92], [0.80, 0.58, 0.62, -0.78], [0.96, 0.34, 0.36, -0.48], [1.04, 0.05, 0.03, -0.06],
];
export const HEAD_TOP = 1.04, HEAD_CHIN = -1.10, FACE_W = 0.84;
/** A point of the head's surface (units of hr): a turns from the front (0) round to the back (±π). */
function skullAt(a, y, kid = 0){
  const [, w0, f, b] = tableAt(SKULL, y);
  // A child's face is rounder: a fuller cheek and a smaller jaw.
  const w = w0 * (1 + 0.08 * kid * gauss(0, y + 0.35, 1, 0.45));
  const s = Math.sin(a), c = Math.cos(a), x = w * spow(s, 0.92), ax = Math.abs(x);
  let z = c >= 0 ? f * c ** 0.72 : b * (-c) ** 0.9;
  if (c > 0) {
    let rise = 0.050 * gauss(ax - 0.30, y - 0.24, 0.26, 0.085);         // the brow
    rise -= 0.075 * gauss(ax - 0.33, y - 0.02, 0.17, 0.105);            // the eye's socket
    const nose = 1 - 0.4 * kid;
    rise += nose * (0.085 * gauss(ax, y + 0.02, 0.085, 0.24) + 0.20 * gauss(ax, y + 0.30, 0.115, 0.105) + 0.05 * gauss(ax - 0.105, y + 0.345, 0.06, 0.055));
    rise += 0.035 * gauss(ax - 0.50, y + 0.20, 0.17, 0.17);             // the cheekbone
    rise -= 0.030 * gauss(ax - 0.30, y + 0.42, 0.14, 0.14);             // beside the mouth
    rise += 0.050 * gauss(ax, y + 0.585, 0.25, 0.115);                  // the mouth's mound
    rise -= 0.022 * gauss(ax, y + 0.575, 0.21, 0.022);                  // between the lips
    rise -= 0.030 * gauss(ax, y + 0.76, 0.22, 0.055);                   // under the lower lip
    rise += 0.060 * gauss(ax, y + 0.93, 0.20, 0.11);                    // the chin
    z += rise * clamp(c * 3, 0, 1);
  }
  return [x, y, z];
}
/** The head, its eyes on y = 0, in metres (hr: about half its height). o: {nu, nv: its grid, kid: 0..1}.
 *  Its uv lays faceCanvas on the front; the sides and the back read the picture's plain skin. */
export function headGeo(THREE, hr, o = {}){
  const nu = o.nu || 28, nv = o.nv || 22, kid = o.kid || 0, pts = [], uvs = [];
  for (let j = 0; j <= nv; j++) {
    const v = j / nv, y = mix(HEAD_CHIN, HEAD_TOP, v), row = [], urow = [];
    for (let i = 0; i < nu; i++) {
      // More of the grid on the face than on the back of the head.
      const u = i / nu, t = (u - 0.5) * TAU, a = t - 0.32 * Math.sin(t), p = skullAt(a, y, kid);
      row.push([p[0] * hr, p[1] * hr, p[2] * hr]);
      const front = Math.cos(a) > 0.04;
      urow.push([front ? clamp(0.5 + p[0] / (2 * FACE_W), 0.03, 0.97) : (p[0] > 0 ? 0.985 : 0.015), clamp((y - HEAD_CHIN) / (HEAD_TOP - HEAD_CHIN), 0.01, 0.99)]);
    }
    pts.push(row); uvs.push(urow);
  }
  return gridGeo(THREE, pts, true, uvs, true);
}
/** One ear, for the side s (−1 or 1), in metres. */
export function earGeo(THREE, hr, s, n = 8){
  const pts = [];
  for (let j = 0; j <= n; j++) {
    const row = [], lat = (j / n - 0.5) * Math.PI;
    for (let i = 0; i < n; i++) {
      const a = i / n * TAU, r = Math.cos(lat);
      row.push([s * (0.745 + 0.075 * r * Math.sin(a) * s * 1 + 0.035) * hr, (0.02 + 0.235 * Math.sin(lat)) * hr, (-0.12 - 0.035 * Math.sin(lat) + 0.125 * r * Math.cos(a)) * hr]);
    }
    pts.push(row);
  }
  return gridGeo(THREE, pts, true, null, true);
}

// ── hair ────────────────────────────────────────────────────────────────────
/** Where the hair starts (y, units of hr) at angle a round the head: the forehead, down past the temple, behind the
 *  ear, and the nape. */
function hairline(a, style){
  const c = Math.cos(a), side = Math.abs(Math.sin(a));
  if (c >= 0) {
    const brow = style === "curly" ? 0.50 : 0.60, fore = brow + 0.035 * gauss(side, 0, 0.2, 1) - 0.05 * gauss(side - 0.45, 0, 0.18, 1);
    return mix(fore, 0.30, smooth((side - 0.70) / 0.26));
  }
  const nape = style === "short" || style === "curly" ? -0.58 : style === "none" ? 0 : -0.40;
  return mix(0.30, nape, smooth((-c) / 0.55));
}
const HAIR_T = { short: [0.035, 0.095], long: [0.05, 0.12], bun: [0.03, 0.07], ponytail: [0.03, 0.075], curly: [0.08, 0.15] };
/** Hair for a cut ("short", "long", "bun", "ponytail", "curly"): [BufferGeometry], in metres on headGeo's head.
 *  The scalp's shell from the hairline to the crown, and what the cut adds. o: {nu, nv, kid}. */
export function hairGeo(THREE, hr, style, o = {}){
  const T = HAIR_T[style];
  if (!T) return [];
  const nu = o.nu || 26, nv = o.nv || 10, kid = o.kid || 0, out = [], pts = [];
  for (let j = 0; j <= nv; j++) {
    const k = j / nv, row = [];
    for (let i = 0; i < nu; i++) {
      // Evenly up to the crown (rows that bunch there fold over each other), the locks' ridges fading out before it.
      const a = (i / nu - 0.5) * TAU, y0 = hairline(a, style), y = mix(y0, HEAD_TOP + 0.02, k * (1.3 - 0.3 * k)), calm = 1 - smooth((k - 0.6) / 0.35);
      const p = skullAt(a, Math.min(y, HEAD_TOP - 0.001), kid), crest = smooth((y - 0.2) / 0.8);
      // Out from the middle of the head, more the higher it is; a lock's ridge every so often (curls: more, and uneven).
      // Under a cap (o.under) it lies flat.
      let lift = mix(T[0], T[1], crest) * Math.min(1, k * 4 + 0.25) * (o.under ? 0.3 : 1);
      if (!o.under) lift += calm * (style === "curly" ? 0.04 * Math.sin(a * 9 + k * 7) * Math.sin(k * 11 + a * 3) : 0.008 * Math.sin(a * 13 + k * 5) * crest);
      const dx = p[0], dy = Math.max(0, p[1] - 0.15) * 1.3, dz = p[2] + 0.06, len = Math.hypot(dx, dy, dz) || 1;
      row.push([(p[0] + dx / len * lift) * hr, (p[1] + dy / len * lift) * hr, (p[2] + dz / len * lift) * hr]);
    }
    pts.push(row);
  }
  // The crown closes on one point (a ring of slivers there would each be lit its own way).
  const top = pts[pts.length - 1], mid = [0, 1, 2].map(k => top.reduce((n, q) => n + q[k], 0) / top.length);
  pts[pts.length - 1] = top.map(() => mid.slice());
  out.push(gridGeo(THREE, pts, true, null, true));
  if (style === "long") {
    // A fall of hair behind the ears to the shoulders: wider than the head, hollow to the face.
    out.push(loftGeo(THREE, [[-1.95, 0.60, 0.34, 0, -0.42], [-1.55, 0.74, 0.44, 0, -0.38], [-1.0, 0.82, 0.56, 0, -0.34], [-0.4, 0.84, 0.66, 0, -0.30],
                             [0.25, 0.80, 0.68, 0, -0.26], [0.6, 0.66, 0.58, 0, -0.24]].map(r => [r[0] * hr, r[1] * hr, r[2] * hr, 0, r[4] * hr]),
                     { n: nu > 20 ? 16 : 10, rings: nu > 20 ? 12 : 7, caps: 3 }));
  }
  if (style === "bun") {
    out.push(loftGeo(THREE, [[0.44, 0.10, 0.10, 0, -0.82], [0.60, 0.30, 0.30, 0, -0.86], [0.80, 0.34, 0.33, 0, -0.86], [1.00, 0.26, 0.26, 0, -0.82], [1.12, 0.08, 0.08, 0, -0.78]]
      .map(r => [r[0] * hr, r[1] * hr, r[2] * hr, 0, r[4] * hr]), { n: nu > 20 ? 12 : 8, rings: 7, caps: 0 }));
  }
  if (style === "ponytail") {
    // From the back of the crown, out and down to between the shoulders, thinning to its end.
    out.push(loftGeo(THREE, [[-1.75, 0.03, 0.03, 0, -0.98], [-1.35, 0.13, 0.11, 0, -1.06], [-0.75, 0.17, 0.15, 0, -1.16], [-0.15, 0.17, 0.15, 0, -1.16],
                             [0.30, 0.14, 0.14, 0, -1.02], [0.52, 0.10, 0.12, 0, -0.84]].map(r => [r[0] * hr, r[1] * hr, r[2] * hr, 0, r[4] * hr]),
                     { n: nu > 20 ? 10 : 7, rings: nu > 20 ? 10 : 6, caps: 3 }));
  }
  return out;
}

// ── the face, painted ───────────────────────────────────────────────────────
const hex = (c) => { const n = parseInt(String(c).slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };
const rgba = (c, a = 1, k = 1) => { const [r, g, b] = hex(c); return `rgba(${Math.round(clamp(r * k, 0, 255))},${Math.round(clamp(g * k, 0, 255))},${Math.round(clamp(b * k, 0, 255))},${a})`; };
const tint = (c, d, t) => { const A = hex(c), B = hex(d); return `rgb(${A.map((v, i) => Math.round(mix(v, B[i], t))).join(",")})`; };
/**
 * The face on a canvas (or null where there is no page to draw on): skin with
 * its light and shade, eyes, brows, the nose's shadow, a mouth, and a beard
 * where there is one. It is laid on headGeo's front by its uv: across, ±FACE_W
 * of hr; up, the chin to the top of the head. colors: {skin, hair, eyes};
 * o: {beard, kid: 0..1, size}.
 */
export function faceCanvas(colors, o = {}){
  if (typeof document === "undefined" || !document.createElement) return null;
  const N = o.size || 256, cv = document.createElement("canvas");
  cv.width = cv.height = N;
  const g = cv.getContext && cv.getContext("2d");
  if (!g || !g.createRadialGradient) return null;
  const skin = colors.skin, hair = colors.hair, eyes = colors.eyes || "#5a3d2b";
  // Head units to pixels: x across the face, y up from the eyes.
  const X = (x) => (0.5 + x / (2 * FACE_W)) * N, Y = (y) => (1 - (y - HEAD_CHIN) / (HEAD_TOP - HEAD_CHIN)) * N;
  const S = N / (2 * FACE_W);
  g.fillStyle = skin; g.fillRect(0, 0, N, N);
  const soft = (x, y, rx, ry, col) => {
    g.save(); g.translate(X(x), Y(y)); g.scale(rx * S, ry * (N / (HEAD_TOP - HEAD_CHIN)));
    const gr = g.createRadialGradient(0, 0, 0, 0, 0, 1);
    gr.addColorStop(0, col); gr.addColorStop(1, col.replace(/[\d.]+\)$/, "0)"));
    g.fillStyle = gr; g.beginPath(); g.arc(0, 0, 1, 0, TAU); g.fill(); g.restore();
  };
  const dark = (a) => rgba(skin, a, 0.52), warm = (a) => `rgba(214,92,84,${a})`, light = (a) => `rgba(255,244,230,${a})`;
  soft(0, 0.52, 0.42, 0.26, light(0.16));                              // the forehead
  for (const s of [-1, 1]) {
    soft(s * 0.33, 0.03, 0.24, 0.16, dark(0.30));                      // the socket
    soft(s * 0.46, -0.28, 0.22, 0.17, warm(0.15));                     // the cheek
    soft(s * 0.13, -0.30, 0.075, 0.09, dark(0.24));                    // beside the nose
    soft(s * 0.62, -0.45, 0.20, 0.40, dark(0.16));                     // the jaw's side
  }
  soft(0, -0.10, 0.06, 0.20, light(0.20));                             // down the nose
  soft(0, -0.40, 0.13, 0.045, dark(0.34));                             // under the nose
  soft(0, -0.76, 0.20, 0.05, dark(0.22));                              // under the lip
  if (o.beard) {
    // A beard: the jaw, the chin and over the lip, thinning up the cheek.
    g.save();
    const gr = g.createLinearGradient(0, Y(-0.25), 0, Y(-1.05));
    gr.addColorStop(0, rgba(hair, 0)); gr.addColorStop(0.3, rgba(hair, 0.85)); gr.addColorStop(1, rgba(hair, 0.95));
    g.fillStyle = gr; g.beginPath();
    g.moveTo(X(-0.80), Y(-0.15)); g.quadraticCurveTo(X(-0.45), Y(-0.42), X(-0.22), Y(-0.43)); g.quadraticCurveTo(X(0), Y(-0.38), X(0.22), Y(-0.43));
    g.quadraticCurveTo(X(0.45), Y(-0.42), X(0.80), Y(-0.15)); g.lineTo(X(0.80), Y(-1.2)); g.lineTo(X(-0.80), Y(-1.2)); g.closePath(); g.fill();
    g.restore();
  }
  const k = 1 + 0.18 * (o.kid || 0);                                   // a child's eyes are bigger for the face
  for (const s of [-1, 1]) {
    const ex = s * 0.32, ey = 0.02, ew = 0.178 * k, eh = 0.094 * k;
    // The white, between two lids.
    g.save(); g.beginPath();
    g.moveTo(X(ex - ew), Y(ey - 0.006)); g.quadraticCurveTo(X(ex - s * 0.02), Y(ey + eh * 1.25), X(ex + ew), Y(ey + 0.012 * s * -1));
    g.quadraticCurveTo(X(ex), Y(ey - eh * 1.05), X(ex - ew), Y(ey - 0.006)); g.closePath();
    g.fillStyle = "#f4f1ec"; g.fill(); g.clip();
    const ir = eh * 0.98;
    const ig = g.createRadialGradient(X(ex), Y(ey + 0.004), 0, X(ex), Y(ey + 0.004), ir * S);
    ig.addColorStop(0, tint(eyes, "#ffffff", 0.22)); ig.addColorStop(0.62, eyes); ig.addColorStop(1, tint(eyes, "#000000", 0.55));
    g.fillStyle = ig; g.beginPath(); g.arc(X(ex), Y(ey + 0.004), ir * S, 0, TAU); g.fill();
    g.fillStyle = "#0c0a09"; g.beginPath(); g.arc(X(ex), Y(ey + 0.004), ir * 0.42 * S, 0, TAU); g.fill();
    g.fillStyle = "rgba(255,255,255,0.9)"; g.beginPath(); g.arc(X(ex - 0.028), Y(ey + 0.03), ir * 0.2 * S, 0, TAU); g.fill();
    g.fillStyle = rgba(skin, 0.38, 0.45); g.fillRect(X(ex - ew), Y(ey + eh * 1.3), 2 * ew * S, eh * 0.5 * (N / (HEAD_TOP - HEAD_CHIN)));   // the lid's shade
    g.restore();
    // The upper lid's line and the lashes' weight, a lighter lower one, and the crease above.
    g.lineCap = "round";
    g.strokeStyle = "rgba(28,18,14,0.92)"; g.lineWidth = Math.max(1.5, N * 0.012);
    g.beginPath(); g.moveTo(X(ex - ew * 1.04), Y(ey - 0.004)); g.quadraticCurveTo(X(ex - s * 0.02), Y(ey + eh * 1.3), X(ex + ew * 1.06), Y(ey + 0.016)); g.stroke();
    g.strokeStyle = rgba(skin, 0.5, 0.42); g.lineWidth = Math.max(1, N * 0.005);
    g.beginPath(); g.moveTo(X(ex - ew * 0.9), Y(ey - 0.016)); g.quadraticCurveTo(X(ex), Y(ey - eh * 1.1), X(ex + ew * 0.9), Y(ey - 0.004)); g.stroke();
    g.beginPath(); g.moveTo(X(ex - ew * 0.95), Y(ey + eh * 1.35)); g.quadraticCurveTo(X(ex), Y(ey + eh * 2.2), X(ex + ew * 0.95), Y(ey + eh * 1.3)); g.stroke();
    // The brow: thicker by the nose, tapering out.
    g.fillStyle = rgba(hair, 0.92, 0.8); g.beginPath();
    g.moveTo(X(s * 0.115), Y(0.215)); g.quadraticCurveTo(X(s * 0.33), Y(0.335), X(s * 0.565), Y(0.225));
    g.quadraticCurveTo(X(s * 0.34), Y(0.275), X(s * 0.125), Y(0.165)); g.closePath(); g.fill();
    // A nostril.
    g.fillStyle = rgba(skin, 0.55, 0.36); g.beginPath(); g.ellipse(X(s * 0.062), Y(-0.385), 0.03 * S, 0.016 * S, s * -0.3, 0, TAU); g.fill();
  }
  // The mouth: the lips' colour, the line between them, a light on the lower lip.
  const lip = tint(skin, "#b0524e", o.beard ? 0.3 : 0.42);
  g.fillStyle = lip; g.beginPath();
  g.moveTo(X(-0.215), Y(-0.575)); g.quadraticCurveTo(X(-0.07), Y(-0.515), X(0), Y(-0.535)); g.quadraticCurveTo(X(0.07), Y(-0.515), X(0.215), Y(-0.575));
  g.quadraticCurveTo(X(0), Y(-0.69), X(-0.215), Y(-0.575)); g.closePath(); g.fill();
  g.strokeStyle = rgba(skin, 0.85, 0.3); g.lineWidth = Math.max(1.2, N * 0.008);
  g.beginPath(); g.moveTo(X(-0.225), Y(-0.572)); g.quadraticCurveTo(X(0), Y(-0.60), X(0.225), Y(-0.572)); g.stroke();
  soft(0, -0.635, 0.09, 0.028, light(0.30));
  if (o.beard) {
    // The moustache over the lip.
    g.fillStyle = rgba(hair, 0.9); g.beginPath();
    g.moveTo(X(-0.27), Y(-0.54)); g.quadraticCurveTo(X(0), Y(-0.40), X(0.27), Y(-0.54)); g.quadraticCurveTo(X(0), Y(-0.515), X(-0.27), Y(-0.54)); g.closePath(); g.fill();
  }
  return cv;
}

// ── the walk ────────────────────────────────────────────────────────────────
// One whole turn of the phase is a step with each leg. A foot is on the floor
// for STANCE of it: put down ahead of the body, it stays where it is while
// the body passes over (so it never slides), its heel rising at the end; then
// it lifts, swings through and is put down again.
const STANCE = 0.6, HEEL_AT = 0.68;       // of the turn on the floor; of the stance, where the heel starts to rise
/**
 * Where a leg is at phase ph (rad) of a walk of `stride` metres a turn:
 * {hip, knee, ankle: the joints' turns (rad, three.js rotation.x), reach: how
 * far the hips must come down for a straight leg to reach its foot}. L1, L2:
 * the thigh's and the shin's lengths; hipY: the hips above the ankle's own
 * height when standing; ball: the ball of the foot ahead of the ankle; ah:
 * the ankle above the floor; lift: how high a swinging foot is carried.
 */
function legAt(ph, stride, d){
  const u = ((ph / TAU) % 1 + 1) % 1, half = stride * STANCE / 2;
  let bz, pitch = 0, up = 0;
  if (u < STANCE) {
    const s = u / STANCE;
    bz = half - s * 2 * half;
    pitch = 0.62 * smooth((s - HEEL_AT) / (1 - HEEL_AT));                  // the heel rises on the ball of the foot
  } else {
    const s = (u - STANCE) / (1 - STANCE), e = smooth(s);
    bz = -half + e * 2 * half;
    up = d.lift * Math.sin(Math.PI * s) ** 1.4;
    pitch = 0.62 * (1 - smooth(s / 0.45)) - 0.16 * Math.sin(Math.PI * smooth((s - 0.4) / 0.6));
  }
  const k = clamp(stride / (d.stride || 1), 0, 1);
  pitch *= k;
  // The ankle (bz: where it is with the foot flat), turned up and forward about the ball of the foot as the heel rises.
  return { z: bz + d.ball - d.ball * Math.cos(pitch) + d.ah * Math.sin(pitch), y: d.ah * Math.cos(pitch) + d.ball * Math.sin(pitch) + up * k,
           pitch, stance: u < STANCE };
}
/** The hip's and the knee's turn that put the ankle at (z ahead, y below the hip: negative), the knee to the front. */
function legIk(z, y, L1, L2){
  const reach = L1 + L2 - 1e-4, dist = clamp(Math.hypot(z, y), Math.abs(L1 - L2) + 1e-4, reach);
  const a = Math.atan2(z, -y) + Math.acos(clamp((L1 * L1 + dist * dist - L2 * L2) / (2 * L1 * dist), -1, 1));
  const knee = Math.PI - Math.acos(clamp((L1 * L1 + L2 * L2 - dist * dist) / (2 * L1 * L2), -1, 1));
  return { hip: -a, knee };
}
/**
 * Put a figure's joints where its walk has them. J: {body, spine, head,
 * legs: [{s, hip, knee, ankle}], arms: [{s, shoulder, elbow}], y0 (the hips'
 * height standing), L1, L2, ah, ball, stride, lift}; phase (rad); amount 0
 * (standing) to 1 (in full stride); breath: an optional slow clock (rad) for
 * someone standing (a card's preview: a house draws nothing for the still).
 */
export function gaitPose(J, phase = 0, amount = 0, breath = null){
  const a = clamp(Number(amount) || 0, 0, 1), ph = Number(phase) || 0, stride = J.stride * a;
  const feet = J.legs.map(g => legAt(ph + (g.s > 0 ? Math.PI : 0), stride, J));
  // The hips: as high as the legs on the floor allow (a straight leg reaches so far), never above standing.
  const hipAbove = J.y0;
  let y = hipAbove - 0.012 * J.y0 * a;
  const span = (J.L1 + J.L2) * 0.997;
  for (const f of feet) if (f.stance || a === 0) y = Math.min(y, Math.sqrt(Math.max(0, span * span - f.z * f.z)) + f.y);
  // over: 1 while the leg on the −x side is in the middle of its stance, −1 for the other.
  const over = Math.cos(ph - STANCE * Math.PI), tw = 0.07 * a * Math.cos(ph);
  J.body.position.y = y;
  J.body.position.x = -0.014 * J.y0 * a * over;                             // over the leg it stands on
  J.body.rotation.y = tw;                                                   // the hips turn with the stride
  J.body.rotation.z = -0.03 * a * over;                                     // and dip on the side whose foot is in the air
  J.legs.forEach((g, i) => {
    const f = feet[i], k = legIk(f.z, f.y - y, J.L1, J.L2);
    g.hip.rotation.x = k.hip; g.knee.rotation.x = k.knee;
    g.ankle.rotation.x = f.pitch - k.hip - k.knee;
    g.hip.rotation.z = -J.body.rotation.z;                                  // the legs stay upright as the hips tip
  });
  const br = breath === null ? 0 : Math.sin(breath);
  if (J.spine) {
    J.spine.rotation.y = -1.9 * tw;                                         // the shoulders against the hips
    J.spine.rotation.x = 0.05 * a + 0.006 * br;
    J.spine.rotation.z = -1.4 * J.body.rotation.z;
    J.spine.scale.set(1, 1 + 0.006 * br, 1 + 0.012 * br);
  }
  if (J.head) { J.head.rotation.y = 0.9 * tw; J.head.rotation.x = -0.03 * a + (breath === null ? 0 : 0.02 * Math.sin(breath * 0.37)); J.head.rotation.z = 0.4 * J.body.rotation.z; }
  for (const g of J.arms) {
    // Back while the leg on its side is ahead, forward (and more bent) while that leg is behind.
    const s = Math.cos(ph + (g.s > 0 ? Math.PI : 0) + 0.2);
    g.shoulder.rotation.x = 0.44 * a * s + 0.03;
    g.shoulder.rotation.z = g.s * (0.085 + 0.02 * a);
    g.elbow.rotation.x = -0.16 - a * (0.16 + 0.34 * Math.max(0, -s)) - (breath === null ? 0 : 0.01 * br);
  }
  return true;
}

/**
 * Sitting (k 1) on a seat seatH metres over the floor, from standing (k 0):
 * the hips come down over the spot the figure stands on to just above the
 * seat, the feet go forward and stay flat on the floor (the knees bend as the
 * hips come down), the back leans a little into the seat and the hands come
 * to rest on the thighs. k between: sitting down or getting up.
 */
export function sitPose(J, seatH, k = 1){
  const a = clamp(Number(k) || 0, 0, 1), e = a * a * (3 - 2 * a);
  gaitPose(J, 0, 0);
  const ys = clamp((Number(seatH) || 0.45) + 0.08 * J.y0, J.ah + 0.25 * J.L2, J.y0);   // the hip joint over the seat
  const y = J.y0 + (ys - J.y0) * e, zf = J.L1 * 0.92 * e;
  J.body.position.set(0, y, 0);
  J.body.rotation.set(0, 0, 0);
  for (const g of J.legs) {
    const q = legIk(zf, J.ah - y, J.L1, J.L2);
    g.hip.rotation.x = q.hip; g.knee.rotation.x = q.knee; g.ankle.rotation.x = -q.hip - q.knee;
    g.hip.rotation.z = g.s * 0.07 * e;                                      // the knees a little apart
  }
  if (J.spine) { J.spine.rotation.set(-0.1 * e, 0, 0); J.spine.scale.set(1, 1, 1); }
  if (J.head) J.head.rotation.set(0.07 * e, 0, 0);
  for (const g of J.arms) {
    g.shoulder.rotation.x = 0.03 - 0.17 * e;
    g.shoulder.rotation.z = g.s * (0.085 + 0.1 * e);
    g.elbow.rotation.x = -0.16 - 0.72 * e;
  }
  return true;
}
/** Standing, one of its idle moments at p (0 to 1 and back to standing):
 *  "shift_l" / "shift_r" the weight onto one leg, the other knee easing;
 *  "look_l" / "look_r" a look round over a shoulder. */
export function idlePose(J, kind, p){
  gaitPose(J, 0, 0);
  const s = Math.sin(Math.PI * clamp(Number(p) || 0, 0, 1)), side = /_r$/.test(String(kind)) ? 1 : -1;
  if (/^shift/.test(String(kind))) {
    J.body.position.x = 0.022 * J.y0 * s * side;
    J.body.rotation.z = -0.035 * s * side;
    for (const g of J.legs) {
      const free = g.s === -side;                                           // the leg the weight comes off
      g.hip.rotation.x = free ? -0.05 * s : 0; g.knee.rotation.x = free ? 0.14 * s : 0; g.ankle.rotation.x = free ? -0.09 * s : 0;
      g.hip.rotation.z = -J.body.rotation.z;
    }
    if (J.spine) J.spine.rotation.z = 0.05 * s * side;
    if (J.head) J.head.rotation.z = -0.03 * s * side;
  } else {
    if (J.spine) J.spine.rotation.y = 0.16 * s * side;
    if (J.head) { J.head.rotation.y = 0.55 * s * side; J.head.rotation.x = -0.04 * s; }
  }
  return true;
}
