// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The names of what Live Aboard tracks (views/live_aboard_raised.js layoutNames: tags, phones, people, a robovac),
// laid out by every map's rule (marker_groups.js layoutMarks) in screen px, over many scenes:
//
//   scenes    2 to 12 named things packed into one room, seen from four sides, from low, the wall's own tilt, steep
//             and straight down, near to far, on a wall-size and a phone-size view, with the rooms' names and chips
//             round them and the view's controls over it: no name on another, on a group's chip, on a room's name or
//             chip or on a control; each one touching its dot's drawing, or joined to it by a line no longer than
//             LEADER_HH of its half height; none past the view's edge
//   steady    the same scenes laid out again and again with each position read a few centimetres off (READ_CM): the
//             flips (a name on another side, a chip formed or gone) counted over 2,000 still layouts: at most
//             FLIPS_MAX, never one back again (nothing hops to and fro), none after the first reading
//   carried   one phone carried across a room past standing ones: it moves its own name; one it passes moves only
//             where the carried phone's own dot came under it, and back against its dot once that has gone (a reading in
//             the owner's house moved a phone 2.5 m and its neighbours' names hopped)
//   crowd     dots on each other (far off, a phone): one chip naming the first and how many more ("first +N", the
//             flat maps' own words), its words clear like a name's; opened by a tap, each its own dot round it with
//             a line to its spot and its name clear
//   cost      the time a layout of the owner's size of scene takes
//
// usage: live_aboard_names.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...], stats: {...} }

import { pathToFileURL } from "node:url";
import { join } from "node:path";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_names.mjs <www/padspan-ha dir>"); process.exit(2); }
const THREE = await import(pathToFileURL(join(WWW, "vendor", "three", "three.module.min.js")).href);
const RA = await import(pathToFileURL(join(WWW, "views", "live_aboard_raised.js")).href);
const MG = await import(pathToFileURL(join(WWW, "views", "marker_groups.js")).href);

const failures = [];
const cases = {};
const stats = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};

// ── the scenes ──────────────────────────────────────────────────────────────
// Made-up names, short and long, as a house's tags and phones read.
const WORDS = ["Visitor's Bag", "Garden Keys", "Spare Phone", "Kid's Tablet", "Dog Collar", "Blue Wallet", "Guest iPhone",
               "Work Pixel 8 Pro", "Bike Tag", "Suitcase", "Umbrella", "Remote", "Sam · Car Keys", "Robovac · 42 %"];
const LABEL_PX = 22, READ_CM = 3, LEADER_HH = 10, FLIPS_MAX = 5;
// A pill as the tracked layer makes it (nameSprite: 30 px bold type, 36 px of ends, 48 px tall, shown LABEL_PX tall).
const pillW = (text, k) => LABEL_PX * k * Math.min(640, Math.ceil(text.length * 16.5) + 36) / 48;
// The views, with their controls (px, as the owner's wall and a phone show them: the compass, ⋯ and Rooms ▾, the People
// and Motion line, the bottom bar, the alarm's dial, the robovac's button).
const VIEWS = {
  wall: { W: 1220, H: 621, k: 1, covers: [[10, 10, 62, 62], [70, 14, 114, 58], [122, 16, 202, 56], [327, 44, 893, 76], [10, 577, 1210, 611],
                                         [1126, 14, 1206, 86], [1136, 473, 1208, 545]] },
  phone: { W: 390, H: 760, k: 1, covers: [[6, 6, 50, 50], [56, 8, 96, 48], [102, 10, 170, 46], [8, 56, 382, 84], [4, 712, 386, 756],
                                         [326, 8, 384, 66], [330, 600, 384, 654]] },
};
const box = (b) => ({ x0: b[0], y0: b[1], x1: b[2], y1: b[3] });
// Cameras as the view places them (live_aboard.js applyCam): four sides; low, the wall's tilt, steep, straight down;
// near to far.
const THETAS = [0.3, 0.785, 2.4, 4.0], PHIS = [1.3, 0.98, 0.6, 0.0015], RADII = [9, 18, 32, 56];
function cameraOf(view, theta, phi, radius){
  const c = new THREE.PerspectiveCamera(40, view.W / view.H, 0.1, 400), s = Math.sin(phi), T = new THREE.Vector3(0, 0.6, 0);
  c.position.set(T.x + radius * s * Math.sin(theta), T.y + radius * Math.cos(phi), T.z + radius * s * Math.cos(theta));
  c.lookAt(T); c.updateMatrixWorld(); c.updateProjectionMatrix();
  return c;
}
let seed = 1;
const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
/** n things packed into one room 6 m x 5 m (a tag carried at 0.9 m; a person's soft marker, its ball at 1.15 m), as
 *  the tracked layer's names().items give them. */
function things(n, k){
  const out = [];
  for (let i = 0; i < n; i++) {
    const x = -3 + rnd() * 6, z = -2.5 + rnd() * 5, person = rnd() < 0.4, text = WORDS[(i * 5 + Math.floor(rnd() * 3)) % WORDS.length] + (i >= WORDS.length ? ` ${i}` : "");
    const y = person ? 1.15 : 0.9, rad = person ? 0.1 : 0.11;
    out.push({ key: `t${i}`, x, z, y, rad, top: y + rad + 0.06, text, w: pillW(text, k), h: LABEL_PX * k * 46 / 48 });
  }
  return out;
}
/** The tracked layer's names().items for these things, each read dx, dz off (m). */
const itemsOf = (T, j = null) => T.map((t, i) => {
  const dx = j ? j[i][0] : 0, dz = j ? j[i][1] : 0;
  return { key: t.key, at: new THREE.Vector3(t.x + dx, t.y, t.z + dz), top: new THREE.Vector3(t.x + dx, t.top, t.z + dz), rad: t.rad, w: t.w, h: t.h, text: t.text };
});
/** The rooms' names and chips round them: this room's and its four neighbours', a name over a chip at each middle. */
function wordsOf(c, view){
  const out = [], _v = new THREE.Vector3();
  for (const [x, z, name] of [[0, 0, "Living Room"], [-6.5, 0, "Kitchen"], [6.5, 0, "Den"], [0, -5.5, "Hall"], [0, 5.5, "Office"]]) {
    const p = RA.screenOf(_v, new THREE.Vector3(x, 0.05, z), c, view.W, view.H);
    if (!p) continue;
    const w = name.length * 9 + 20;
    out.push({ x0: p[0] - w / 2, y0: p[1] - 22, x1: p[0] + w / 2, y1: p[1], id: `name ${name}` }, { x0: p[0] - 28, y0: p[1] + 2, x1: p[0] + 28, y1: p[1] + 22, id: `chip ${name}` });
  }
  return out;
}
const area = (a, b) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
const pad = RA.NAMES.pad;
/** What one layout shows, judged: the pills (each name and chip's words, as drawn: the layout's box less its pad). */
function judge(L, list, view, over, words){
  const drawn = L.labels.map(l => ({ x0: l.x - l.hw + pad, y0: l.y - l.hh + pad, x1: l.x + l.hw - pad, y1: l.y + l.hh - pad, l }));
  const chipBoxes = L.chips.map(c => ({ x0: c.x - c.r, y0: c.y - c.r, x1: c.x + c.r, y1: c.y + c.r, key: c.key }));
  const bad = [];
  drawn.forEach((A, i) => {
    drawn.forEach((B, j) => { if (j > i && area(A, B) > 0) bad.push({ a: A.l.key, b: B.l.key, area: area(A, B) }); });
    for (const C of chipBoxes) if (C.key !== A.l.key && area(A, C) > 0) bad.push({ a: A.l.key, b: C.key, area: area(A, C) });
    for (const O of over) if (area(A, O) > 0) bad.push({ a: A.l.key, b: O.id || "control", area: area(A, O) });
    if (A.x0 < 0 || A.y0 < 0 || A.x1 > view.W || A.y1 > view.H) bad.push({ a: A.l.key, b: "edge", area: -1 });
  });
  // Each name: touching its dot (no line) or joined by a line no longer than LEADER_HH half heights.
  const far = [];
  for (const l of L.labels) {
    if (l.kind !== "name") continue;
    const d = L.dots.find(x => x.key === l.key), m = list.find(x => x.key === l.key);
    if (!d || !m) continue;
    const r = Math.max(m.ink || 0, Math.max(RA.NAMES.r * view.k, m.r || 0));
    const gx = Math.max(0, Math.abs(d.x - l.x) - l.hw), gy = Math.max(0, Math.abs(d.y - l.y) - l.hh), gapPx = Math.hypot(gx, gy) - r;
    if (l.leader) { const len = Math.hypot(l.leader[2] - l.leader[0], l.leader[3] - l.leader[1]); if (len > LEADER_HH * l.hh) far.push({ key: l.key, len }); }
    else if (gapPx > 3) far.push({ key: l.key, gap: gapPx });
  }
  void words;
  // Lines that run over another pill, a room's words or a control (a line under another's name reads as that name's).
  const seg = (a, x0, y0, x1, y1) => { let t0 = 0, t1 = 1; const dx = a[2] - a[0], dy = a[3] - a[1];
    for (const [p, q] of [[-dx, a[0] - x0], [dx, x1 - a[0]], [-dy, a[1] - y0], [dy, y1 - a[1]]]) { if (p === 0) { if (q < 0) return false; continue; } const r = q / p; if (p < 0) { if (r > t1) return false; if (r > t0) t0 = r; } else { if (r < t0) return false; if (r < t1) t1 = r; } }
    return t1 - t0 > 1e-6; };
  let crossing = 0;
  for (const A of drawn) if (A.l.leader && (drawn.some(B => B !== A && seg(A.l.leader, B.x0, B.y0, B.x1, B.y1)) || over.some(O => seg(A.l.leader, O.x0, O.y0, O.x1, O.y1)))) crossing++;
  return { bad, far, crossing, chips: L.chips.length, leaders: L.labels.filter(l => l.leader).length, labels: L.labels.length };
}
const _v = new THREE.Vector3();
function layOne(view, c, items, memo, open){
  const list = RA.namesOnScreen(_v, items, c, view.W, view.H);
  const words = wordsOf(c, view), over = [...view.covers.map(box).map((b, i) => ({ ...b, id: `control ${i}` })), ...words];
  const L = RA.layoutNames(list, { over, bounds: [0, 0, view.W, view.H], memo, size: view.W, open: open || new Set(), k: view.k,
                                   widthOf: (t) => pillW(t, view.k) });
  return { L, list, over, words };
}

// ── every scene ─────────────────────────────────────────────────────────────
await tryCase("scenes: 2 to 12 names in one room, four sides, low to straight down, near to far, wall and phone: none on another, a chip, a room's words or a control; each by its dot or on a line; none off the view", async () => {
  let scenes = 0, laid = 0, withChips = 0, withLines = 0, crossing = 0, worst = null;
  const bad = [], far = [];
  for (const [vk, view] of Object.entries(VIEWS)) {
    for (const theta of THETAS) for (const phi of PHIS) for (const radius of RADII) for (let n = 2; n <= 12; n += 2) for (let rep = 0; rep < 2; rep++) {
      seed = 1000 * n + 97 * rep + Math.round(theta * 10) + Math.round(phi * 100) * 7 + radius;
      const c = cameraOf(view, theta, phi, radius), T = things(n, view.k);
      const { L, list, over, words } = layOne(view, c, itemsOf(T), {}, null);
      const J = judge(L, list, view, over, words);
      scenes++; laid += J.labels; crossing += J.crossing; if (J.chips) withChips++; if (J.leaders) withLines++;
      if (J.bad.length) { bad.push({ vk, theta, phi, radius, n, rep, bad: J.bad.slice(0, 4) }); if (!worst) worst = { vk, theta, phi, radius, n, rep, labels: L.labels.map(l => [l.key, l.kind, l.text || "", Math.round(l.x), Math.round(l.y)]) }; }
      if (J.far.length) far.push({ vk, theta, phi, radius, n, rep, far: J.far.slice(0, 3) });
    }
  }
  stats.scenes = { scenes, labels: laid, withChips, withLines, crossingLines: crossing, bad: bad.length, far: far.length };
  check("scenes: 2 to 12 names in one room, four sides, low to straight down, near to far, wall and phone: none on another, a chip, a room's words or a control; each by its dot or on a line; none off the view",
    scenes === 2 * 4 * 4 * 4 * 6 * 2 && !bad.length && !far.length && withChips > 0 && withLines > 0,
    { scenes, bad: bad.slice(0, 6), badN: bad.length, far: far.slice(0, 6), farN: far.length, worst });
});

// ── steady ──────────────────────────────────────────────────────────────────
await tryCase("steady: laid out again and again with every position read a few centimetres off, a name settles at most once and never hops back", async () => {
  let layouts = 0, flips = 0, later = 0;
  const where = [], times = new Map();
  const views = [["wall", 0.785, 0.98, 32], ["wall", 0.785, 0.98, 18], ["wall", 2.4, 0.6, 18], ["phone", 0.785, 0.98, 18], ["phone", 4.0, 0.0015, 18]];
  for (const [vk, theta, phi, radius] of views) for (const n of [4, 6, 8, 10]) {
    const view = VIEWS[vk], c = cameraOf(view, theta, phi, radius);
    seed = 7 * n + radius + Math.round(phi * 100);
    const T = things(n, view.k), memo = {};
    let last = null;
    for (let i = 0; i < 100; i++) {
      const j = T.map(() => [(rnd() * 2 - 1) * READ_CM / 100, (rnd() * 2 - 1) * READ_CM / 100]);
      const { L } = layOne(view, c, itemsOf(T, j), memo, null);
      // Each name's spot (its side of its dot, or out on a line), and what is a chip.
      const now = new Map([...memo.spots].filter(([k]) => k.startsWith("name|") || k.startsWith("chip|")));
      const chips = L.chips.map(x => x.key).sort().join(",");
      if (last) {
        let f = 0;
        const id = `${vk} ${theta} ${phi} ${radius} ${n} `;
        for (const [k, v] of now) if (last.spots.has(k) && last.spots.get(k) !== v) { f++; times.set(id + k, (times.get(id + k) || 0) + 1); }
        if (chips !== last.chips) { f++; times.set(id + "chips", (times.get(id + "chips") || 0) + 1); }
        if (f) where.push({ vk, theta, phi, radius, n, i, f });
        if (f && i > 1) later += f;
        flips += f;
      }
      last = { spots: now, chips };
      layouts++;
    }
  }
  const twice = [...times].filter(([, v]) => v > 1);
  stats.steady = { layouts, flips, afterFirstReading: later, twice: twice.length, readCm: READ_CM };
  check("steady: laid out again and again with every position read a few centimetres off, a name settles at most once and never hops back",
    layouts === 2000 && flips <= FLIPS_MAX && !twice.length && later === 0, { layouts, flips, later, twice, where: where.slice(0, 8) });
});

// ── carried ─────────────────────────────────────────────────────────────────
await tryCase("carried: a phone carried across the room past standing ones moves its own name; one it passes, only for its dot", async () => {
  let walks = 0, passedMoves = 0, carriedMoves = 0, pushed = 0, back = 0;
  const where = [];
  for (const [vk, theta, phi, radius] of [["wall", 0.785, 0.98, 32], ["wall", 0.785, 0.98, 18], ["phone", 0.785, 0.98, 18], ["wall", 2.4, 0.6, 18]]) for (const n of [3, 5, 7]) {
    const view = VIEWS[vk], c = cameraOf(view, theta, phi, radius);
    seed = 31 * n + radius;
    const T = things(n, view.k), memo = {};
    // The carried one: from one wall of the room to the other, 25 cm a reading.
    const P = { key: "walker", x: -3, z: 0.2, y: 1.15, rad: 0.1, top: 1.31, text: "Guest iPhone", w: pillW("Guest iPhone", view.k), h: LABEL_PX * view.k * 46 / 48 };
    let last = null, lastL = null;
    for (let i = 0; i <= 24; i++) {
      P.x = -3 + i * 0.25;
      const { L } = layOne(view, c, itemsOf([...T, P]), memo, null);
      const now = new Map([...memo.spots].filter(([k]) => k.startsWith("name|")));
      if (last) for (const [k, v] of now) if (last.has(k) && last.get(k) !== v) {
        if (k === "name|walker") { carriedMoves++; continue; }
        passedMoves++;
        // Where it stood: under the carried phone's dot now? Or out on a line, now back against its own dot?
        const was = lastL.labels.find(l => l.kind === "name" && "name|" + l.key === k), w = L.dots.find(d => d.key === "walker");
        const ink = w ? Math.max(RA.NAMES.r * view.k, w.r) + 1 : 0, nowL = L.labels.find(l => l.kind === "name" && "name|" + l.key === k);
        if (was && w && area({ x0: was.x - was.hw, y0: was.y - was.hh, x1: was.x + was.hw, y1: was.y + was.hh }, { x0: w.x - 2 * ink, y0: w.y - 2 * ink, x1: w.x + 2 * ink, y1: w.y + 2 * ink }) > 0) pushed++;
        else if (was && was.leader && nowL && !nowL.leader) back++;
        else where.push({ vk, radius, n, i, k });
      }
      last = now; lastL = L;
    }
    walks++;
  }
  stats.carried = { walks, carriedMoves, passedMoves, pushedByItsDot: pushed, backAfter: back, other: where.length };
  check("carried: a phone carried across the room past standing ones moves its own name; one it passes, only for its dot",
    walks === 12 && carriedMoves > 0 && !where.length, { walks, passedMoves, carriedMoves, pushed, back, where: where.slice(0, 6) });
});

// ── crowd ───────────────────────────────────────────────────────────────────
await tryCase("crowd: dots on each other are one chip naming the first and how many more, its words clear; opened, each its dot round it, a line to its spot, its name clear", async () => {
  const view = VIEWS.phone, c = cameraOf(view, 0.785, 0.98, 56);
  // Five things within 30 cm of each other, far off on a phone: their dots on each other.
  const T = ["Visitor's Bag", "Garden Keys", "Spare Phone", "Kid's Tablet", "Dog Collar"].map((text, i) => ({
    key: `c${i}`, x: 0.3 * Math.cos(i), z: 0.3 * Math.sin(i), y: 0.9, rad: 0.11, top: 1.07, text, w: pillW(text, 1), h: LABEL_PX * 46 / 48 }));
  const memo = {}, closed = layOne(view, c, itemsOf(T), memo, null);
  const ch = closed.L.chips[0], words = closed.L.labels.find(l => l.kind === "chip");
  const J0 = judge(closed.L, closed.list, view, closed.over, closed.words);
  const opened = layOne(view, c, itemsOf(T), memo, new Set(ch ? [ch.key] : []));
  const J1 = judge(opened.L, opened.list, view, opened.over, opened.words);
  const ring = opened.L.dots.filter(d => d.leg), names = opened.L.labels.filter(l => l.kind === "name");
  check("crowd: dots on each other are one chip naming the first and how many more, its words clear; opened, each its dot round it, a line to its spot, its name clear",
    closed.L.chips.length === 1 && ch.n === 5 && !closed.L.labels.some(l => l.kind === "name") && words && /^.+ \+4$/.test(words.text)
    && words.text === MG.chipLabel(ch.ms.map(m => m.label), 5) && !J0.bad.length
    && opened.L.chips[0].open && ring.length === 5 && names.length === 5 && !J1.bad.length && !J1.far.length,
    { chips: closed.L.chips.map(x => ({ n: x.n, key: x.key })), words: words && words.text, J0: J0.bad, ring: ring.length, names: names.length, J1: J1.bad, far: J1.far });
});

// ── cost ────────────────────────────────────────────────────────────────────
await tryCase("cost: a layout of eight names on the wall takes well under a frame", async () => {
  const view = VIEWS.wall, c = cameraOf(view, 0.785, 0.98, 32);
  seed = 42;
  const T = things(8, 1), memo = {};
  for (let i = 0; i < 20; i++) layOne(view, c, itemsOf(T), memo, null);      // warm
  const t0 = performance.now(), N = 500;
  for (let i = 0; i < N; i++) layOne(view, c, itemsOf(T), memo, null);
  const ms = (performance.now() - t0) / N;
  stats.cost = { msPerLayout: Math.round(ms * 1000) / 1000, names: 8 };
  check("cost: a layout of eight names on the wall takes well under a frame", ms < 4, { ms });
});

process.stdout.write(JSON.stringify({ cases, failures, stats }) + "\n", () => process.exit(0));   // exit only once the result is written (a pipe holds 64 KiB)
