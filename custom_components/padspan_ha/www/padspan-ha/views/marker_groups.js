// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// One device's marker never hides another's (the owner, 2026-12-14: "One beacon should never hide another, put both
// in the label, or find a better solution"), and a marker a step from another keeps its own spot (2026-12-22: "In a
// large room with lots of space for individual location spotting of beacons, you code grabs a bunch and puts them
// together. Kinda killing the purpose of the software. You need an in between step where beacons not right on top of
// each other still can be displayed"). Markers whose NAME plates would touch used to be one group with one plate
// listing every name, and a group's taller plate took in the next marker too: four tags metres apart in his living
// room were one list. One rule now for every map that draws devices (the Atlas's beacons, iso_lights.js beaconLayout;
// the Overview's Tilted map, overview.js; its Flat map, plan_viewer.js), all through layoutMarks below:
//
//   a marker   its own dot at its own spot, at a steady size on the screen (each map gives its sizes as it shows them)
//   its name   beside its dot; where names would meet, one steps to another side, or further out with a thin line
//              back to its dot (placeNames, nameSpots, leaderOf; the Atlas's room names use the same placer)
//   a group    only markers whose DOTS would overlap by more than half at the size the map shows (the owner's own
//              "text offset?": the names step aside, so two dots that only touch stay two): one chip with how many and
//              who (chipLabel: two or three names, or the first and how many more), which a tap opens into its
//              members round it, each with its name and a line to its own spot; a tap on it closes it
//   steady     a map keeps what it drew last time (layoutMarks opts.memo): two that were one group stay one until
//              they are STICK times as far apart, and a name beside its dot stays on that side while that is still
//              clear, so a pair wobbling round the line poll after poll does not blink between a chip and two dots; a
//              name further out on a line stays there while that is clear too, but goes back beside its dot the
//              first time a spot there is clear, so one a crowd pushed out comes back once it has gone
//
// Where PadSpan placed a device never changes here: this is the drawing only. Pure (but for onResize at the end, the
// maps' one shared watch on the page): one unit in, the same unit out; each map measures its markers and draws them.
// hitOf and hitBox at the end: what a tap on the Overview's maps opens, one rule for both.

/** How much further apart two markers that were one group last time may stand and still be one. */
export const STICK = 1.3;

/** Markers whose dots overlap by more than half (the smaller one's middle under the other), as groups (single link:
 *  A on B, B on C, all three are one group). marks: [{key, x, y, radius}] in one unit. stuck(p, q): true for two that
 *  were one group last time, which stay one until STICK times as far apart. Returns [{members, cx, cy}], the members
 *  in the order given, each group's middle the mean of its members' spots; groups in the order of their first member.
 *  Each mark is held against those in its own and the next cells of a grid as big as two can be apart and still be
 *  one, so a crowd of hundreds costs about what a few do. */
export function groupMarks(marks, stuck){
  const list = (marks || []).filter(m => m && Number.isFinite(m.x) && Number.isFinite(m.y));
  const parent = list.map((_m, i) => i);
  const find = (i) => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const rad = (m) => (m.radius > 0 ? m.radius : 0);
  const stick = typeof stuck === "function" ? stuck : null;
  const cell = list.reduce((a, m) => Math.max(a, rad(m)), 0) * (stick ? STICK : 1);
  if (cell > 0) {
    const grid = new Map(), at = (v) => Math.floor(v / cell), K = (ix, iy) => ix * 4194304 + iy;
    list.forEach((m, i) => { const k = K(at(m.x), at(m.y)); const a = grid.get(k); if (a) a.push(i); else grid.set(k, [i]); });
    list.forEach((p, i) => {
      const ix = at(p.x), iy = at(p.y);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        for (const j of grid.get(K(ix + dx, iy + dy)) || []) {
          if (j <= i) continue;
          const q = list[j], reach = Math.max(rad(p), rad(q)) * (stick && stick(p, q) ? STICK : 1);
          if (Math.hypot(p.x - q.x, p.y - q.y) < reach) {
            const ri = find(i), rj = find(j);
            if (ri !== rj) parent[Math.max(ri, rj)] = Math.min(ri, rj);
          }
        }
      }
    });
  }
  const byRoot = new Map();
  list.forEach((m, i) => {
    const r = find(i);
    if (!byRoot.has(r)) byRoot.set(r, []);
    byRoot.get(r).push(m);
  });
  return [...byRoot.values()].map(members => ({
    members,
    cx: members.reduce((a, m) => a + m.x, 0) / members.length,
    cy: members.reduce((a, m) => a + m.y, 0) / members.length,
  }));
}

/** Where a group's chip of radius r stands: its members' middle, where that is under the chip with one of them;
 *  else on the member nearest it. A long chain's middle can fall in a room none of them is in. */
export function chipSpot(members, r){
  const n = members.length, mx = members.reduce((a, m) => a + m.x, 0) / n, my = members.reduce((a, m) => a + m.y, 0) / n;
  let best = members[0], d0 = Infinity;
  for (const m of members) { const d = Math.hypot(m.x - mx, m.y - my); if (d < d0) { d0 = d; best = m; } }
  return d0 <= r ? [mx, my] : [best.x, best.y];
}

/** groupMarks until nothing overlaps: a group's chip is bigger than one dot and can cover a dot none of its members
 *  did. radiusOf(members) is the radius a group of those members is drawn with (one member: its own dot's); each
 *  group's cx, cy is where its chip stands (chipSpot). lastOf(mark): the group it was in last time (layoutMarks
 *  opts.memo), or none. Each round groups the groups; it stops when a round merges nothing (at most one round per
 *  mark, as every round that goes on merges at least two groups). */
export function groupUntilApart(marks, radiusOf, lastOf){
  const was = typeof lastOf === "function" ? lastOf : null;
  const spot = (g) => { const [cx, cy] = chipSpot(g.members, radiusOf(g.members)); return { members: g.members, cx, cy }; };
  let groups = groupMarks(marks, was && ((p, q) => { const a = was(p); return a !== undefined && a === was(q); })).map(spot);
  for (let round = 0; round < (marks || []).length; round++) {
    const units = groups.map((g, i) => ({ key: i, x: g.cx, y: g.cy, radius: radiusOf(g.members), g,
                                         ids: was ? new Set(g.members.map(was).filter(v => v !== undefined)) : null }));
    const next = groupMarks(units, was && ((u, v) => [...u.ids].some(id => v.ids.has(id))));
    if (next.length === groups.length) break;
    groups = next.map(u => spot({ members: u.members.flatMap(x => x.g.members) }));
  }
  return groups;
}

/** A group's members in the order the map draws them round its opened chip (from the top, clockwise) and names them:
 *  present before away, then by where they stand left to right, then by name. */
export function orderMembers(members, isAway, nameOf){
  return [...(members || [])].sort((a, b) =>
    (isAway(a) ? 1 : 0) - (isAway(b) ? 1 : 0)
    || a.x - b.x
    || String(nameOf(a)).localeCompare(String(nameOf(b))));
}

/** Where each of n dots stands in a group's row, as offsets from its middle: `step` apart, centred. */
export function rowOffsets(n, step){
  const out = [];
  for (let i = 0; i < n; i++) out.push((i - (n - 1) / 2) * step);
  return out;
}

/** A name cut to `max` characters with "…", never mid-way through a short one. */
export function shortName(name, max){
  const s = String(name ?? "");
  return max > 1 && s.length > max ? s.slice(0, max - 1).trimEnd() + "…" : s;
}

/** A group's id for the map's keyed glide (iso_motion.js mergeObjectLayer): the same members, the same id, whatever
 *  order they come in; a group that gains or loses a member is a new one. */
export function groupKey(keys){
  return "grp:" + [...keys].map(String).sort().join("|");
}

// ── Names that step aside ────────────────────────────────────────────────────
// Between "apart" and "one group" (the owner, 2026-12-22: "You need an in between step where beacons not right on
// top of each other still can be displayed"): two markers a step apart each keep their own dot where they stand, and
// their names move off each other, to another side of their dot or further out with a thin line back to it. The
// Atlas places its room names the same way (atlas_aboard.js clearNames: "a room's name is never under a badge or a
// tag's name"): one placer for both.

/** What a closed group's chip says beside it (the owner, 2026-12-14: "put both in the label"): two or three names,
 *  all of them; more, the first and how many more ("Utility Trailer +3"). names: the members' names in order (the
 *  ones the map shows), n: how many members (names.length unless said); "" when none is named. */
export function chipLabel(names, n){
  const ns = (names || []).map(s => String(s ?? "")).filter(Boolean), all = n > 0 ? n : ns.length;
  if (!ns.length) return "";
  return ns.length === all && all <= 3 ? ns.join(", ") : `${ns[0]} +${all - 1}`;
}

/** Where each name goes. names: [{spots: [[x, y, step?], ...] (its own spot first), hw, hh (its half size), z?,
 *  prefer?}], over: [{x0, y0, x1, y1, z?}] what names keep clear of (z: only names on the same z, when both say),
 *  opts.bounds: {x0, y0, x1, y1} (or [x0, y0, x1, y1]) the map's edges, past which a name is cut off (what of it is
 *  past them counts as covered). In turn, each name stays at its spot `prefer` (where it stood last time) while that
 *  is clear; else it goes to the first of its spots that nothing in `over` is under and no other name is on, else to
 *  the spot covered least. A name still to come counts where it stood (its first spot when it stood nowhere), so two
 *  in a still crowd do not undo each other's choice poll after poll. One out on a line (step over 0: nameSpots) goes
 *  back against its marker the first time a spot there is clear: what pushed it out may have gone.
 *  Returns [{i, at, under}] for each name: the spot taken (its index and [x, y]) and how much is under it there (0:
 *  clear); a name with no spots gets {i: -1, at: null}. What is under a spot is looked up in a grid of cells about a
 *  name's size, so hundreds of names cost about what a few do. */
export function placeNames(names, over, opts = {}){
  const list = names || [];
  const obs = (over || []).filter(o => o && [o.x0, o.y0, o.x1, o.y1].every(Number.isFinite));
  const B = boxOf(opts.bounds);
  const has = (N) => N && Array.isArray(N.spots) && N.spots.length > 0;
  const pref = (N) => (Number.isInteger(N.prefer) && N.prefer >= 0 && N.prefer < N.spots.length ? N.prefer : -1);
  const step = (N, i) => N.spots[i][2] || 0;
  const at = list.map(N => (has(N) ? N.spots[Math.max(0, pref(N))] : null));
  const same = (a, b) => a === undefined || b === undefined || a === b;
  const area = (x0, y0, x1, y1, x, y, hw, hh) =>
    Math.max(0, Math.min(x1, x + hw) - Math.max(x0, x - hw)) * Math.max(0, Math.min(y1, y + hh) - Math.max(y0, y - hh));
  // The grid: cells a name's mean size each way (names are wide and short); what spans more than MAX_CELLS of them is
  // held against every spot.
  const sized = list.filter(has), MAX_CELLS = 4096;
  const mean = (f) => (sized.length ? Math.max(1e-9, 2 * sized.reduce((a, N) => a + f(N), 0) / sized.length) : 1);
  const cw = mean(N => N.hw), ch = mean(N => N.hh);
  const K = (ix, iy) => ix * 4194304 + iy;
  const cellsOf = (x0, y0, x1, y1, fn) => {
    const a = Math.floor(x0 / cw), b = Math.floor(x1 / cw), c = Math.floor(y0 / ch), d = Math.floor(y1 / ch);
    if ((b - a + 1) * (d - c + 1) > MAX_CELLS) return false;
    for (let ix = a; ix <= b; ix++) for (let iy = c; iy <= d; iy++) fn(K(ix, iy));
    return true;
  };
  const put = (grid, wide, i, x0, y0, x1, y1) => {
    if (!cellsOf(x0, y0, x1, y1, (k) => { const s = grid.get(k); if (s) s.add(i); else grid.set(k, new Set([i])); })) wide.add(i);
  };
  const og = new Map(), oWide = new Set();
  obs.forEach((o, i) => put(og, oWide, i, o.x0, o.y0, o.x1, o.y1));
  const ng = new Map(), nWide = new Set();
  const nameBox = (m) => [at[m][0] - list[m].hw, at[m][1] - list[m].hh, at[m][0] + list[m].hw, at[m][1] + list[m].hh];
  const putName = (m) => put(ng, nWide, m, ...nameBox(m));
  const takeName = (m) => {
    nWide.delete(m);
    const [x0, y0, x1, y1] = nameBox(m);
    cellsOf(x0, y0, x1, y1, (k) => { const s = ng.get(k); if (s) s.delete(m); });
  };
  list.forEach((N, m) => { if (at[m]) putName(m); });
  const seen = new Int32Array(obs.length);
  let stamp = 0;
  const under = (n, N, [x, y]) => {
    const x0 = x - N.hw, y0 = y - N.hh, x1 = x + N.hw, y1 = y + N.hh;
    let u = 0, onName = false;
    stamp++;
    const ob = (i) => {
      if (seen[i] === stamp) return;
      seen[i] = stamp;
      const o = obs[i];
      if (same(o.z, N.z)) u += area(o.x0, o.y0, o.x1, o.y1, x, y, N.hw, N.hh);
    };
    const nm = (m) => {
      if (onName || m === n || !at[m] || !same(list[m].z, N.z)) return;
      const [a0, b0, a1, b1] = nameBox(m);
      if (area(a0, b0, a1, b1, x, y, N.hw, N.hh) > 0) onName = true;
    };
    if (cellsOf(x0, y0, x1, y1, (k) => { for (const i of og.get(k) || []) ob(i); for (const m of ng.get(k) || []) nm(m); })) {
      for (const i of oWide) ob(i);
      for (const m of nWide) nm(m);
    } else {
      obs.forEach((_o, i) => ob(i));
      list.forEach((_M, m) => nm(m));
    }
    if (B && !(x0 >= B.x0 && x1 <= B.x1 && y0 >= B.y0 && y1 <= B.y1)) u += 4 * N.hw * N.hh - area(B.x0, B.y0, B.x1, B.y1, x, y, N.hw, N.hh);
    return u + (onName ? 1e9 : 0);
  };
  return list.map((N, n) => {
    if (!at[n]) return { i: -1, at: null, under: 0 };
    let best = -1, least = Infinity;
    const p = pref(N);
    if (p >= 0 && under(n, N, N.spots[p]) === 0) {
      best = p; least = 0;
      if (step(N, p) > 0) for (let i = 0; i < N.spots.length; i++) if (!step(N, i) && under(n, N, N.spots[i]) === 0) { best = i; break; }
    }
    if (best < 0) for (let i = 0; i < N.spots.length; i++) {
      const u = under(n, N, N.spots[i]);
      if (u < least) { least = u; best = i; }
      if (!u) break;
    }
    takeName(n);
    at[n] = N.spots[best];
    putName(n);
    return { i: best, at: N.spots[best], under: least };
  });
}

/** {x0, y0, x1, y1} from that or [x0, y0, x1, y1]; null when it is neither. */
function boxOf(b){
  const o = Array.isArray(b) ? { x0: b[0], y0: b[1], x1: b[2], y1: b[3] } : b;
  return o && [o.x0, o.y0, o.x1, o.y1].every(Number.isFinite) && o.x1 > o.x0 && o.y1 > o.y0 ? o : null;
}

/** The spots a marker's name can stand at, best first, round a marker at (x, y) of radius r: hw, hh the name's half
 *  size, gap the space between name and marker (all in one unit). Against the marker first (above, where a name
 *  always stood, then below, right, left, and above or below to either side), then up to three steps further out
 *  each way. [x, y, step]: step 0 touches the marker, 1 to 3 stand off it (a thin line back: leaderOf). */
export function nameSpots(x, y, r, hw, hh, gap = 0){
  const up = r + gap + hh, side = r + gap + hw, dv = 2 * hh + Math.max(gap, hh / 2), dh = 2 * hh;
  const out = [[x, y - up, 0], [x, y + up, 0], [x + side, y, 0], [x - side, y, 0],
               [x + hw, y - up, 0], [x - hw, y - up, 0], [x + hw, y + up, 0], [x - hw, y + up, 0]];
  for (let k = 1; k <= 3; k++) {
    out.push([x, y - up - k * dv, k], [x, y + up + k * dv, k], [x + side + k * dh, y, k], [x - side - k * dh, y, k],
             [x + hw + k * dh, y - up - k * dv, k], [x - hw - k * dh, y - up - k * dv, k],
             [x + hw + k * dh, y + up + k * dv, k], [x - hw - k * dh, y + up + k * dv, k]);
  }
  return out;
}

/** The thin line from a marker (x, y, radius r) to its name standing off it (centre cx, cy, half size hw, hh): from
 *  the marker's edge to the name's nearest point, [x1, y1, x2, y2]; null when the name touches the marker. */
export function leaderOf(x, y, r, cx, cy, hw, hh){
  const px = Math.max(cx - hw, Math.min(x, cx + hw)), py = Math.max(cy - hh, Math.min(y, cy + hh));
  const d = Math.hypot(px - x, py - y);
  if (!(d > r)) return null;
  return [x + (px - x) * r / d, y + (py - y) * r / d, px, py];
}

// ── One map's markers, laid out ──────────────────────────────────────────────

/** A map's markers laid out for the size they show at (the rule at the top of this file): the one layout every map
 *  goes by. All in one unit, the map's own, with every size as the screen shows it (each map turns its pixels into
 *  its units first, so zooming in gives markers room and zooming out runs them together).
 *  marks: [{key, x, y, r (its dot's radius: dots more than half on each other are a group), ink? (how far round its spot its
 *    drawing reaches, what names stand clear of; r unless said), chip? (the radius of a group's chip it is in; 1.5 r
 *    unless said), name?: {hw, hh, gap} (its name's half size and its space from the dot), under?: {hw, hh, gap} (a
 *    second plate under the dot, drawn only where it is clear: Traceback's room, the Overview's "By signal"),
 *    away?, label? (for the order round an opened chip), ...the map's own}]
 *  opts: {open: Set of the groups a tap opened (groupKey), over: what names keep clear of besides the markers
 *    ([x0, y0, x1, y1] or {x0, y0, x1, y1}), px: one screen pixel in this unit (a dot's margin), bounds: the map's
 *    edges ([x0, y0, x1, y1] or {x0, y0, x1, y1}: names and an opened group's ring stay inside them), chipName(ms):
 *    what a closed chip of these members says beside it, {text, hw, hh, gap} (chipLabel; null: nothing), memo: an
 *    object the map keeps from one layout to the next (layoutMarks keeps in it which were one group and where each
 *    name stood, at which size: two that were one stay one until STICK times as far apart, a name beside its dot stays
 *    on that side while clear; a map that lays out in screen pixels whatever its size gives it only layouts made at
 *    its real one), size: the size the map shows at, for its memo (px unless said; a map that lays out in screen
 *    pixels, so whose px is 1 at every size, says its width on the screen)}.
 *  Returns {dots: [{key, m, x, y, r, leg}] (a member of an opened group stands round its chip, leg: [its own spot,
 *  where it stands]), chips: [{key, n, x, y, r, open, ms}] (ms: its members in order), labels: [{key, m, kind ("name",
 *  "under", or "chip": a closed chip's, m null, its words in text), x, y, hw, hh, leader}] (leader: [x1, y1, x2, y2]
 *  from the dot's or the chip's edge to a name standing off it)}. */
export function layoutMarks(marks, opts = {}){
  const px = Number(opts.px) > 0 ? Number(opts.px) : 0;
  const open = opts.open instanceof Set ? opts.open : new Set();
  const B = boxOf(opts.bounds);
  const memo = opts.memo && typeof opts.memo === "object" ? opts.memo : null;
  // What it drew last time counts only at the size it drew it at (memo.size: opts.size, else its screen pixel): a
  // layout for another size (one made before the map was on the screen, or before a zoom) starts afresh, or a pair one
  // there would be held together where they are apart.
  const size = Number(opts.size) > 0 ? Number(opts.size) : px;
  if (memo && !(Math.abs((Number(memo.size) || 0) - size) <= 0.02 * size && memo.groups instanceof Map && memo.spots instanceof Map)) {
    memo.groups = new Map(); memo.spots = new Map();
  }
  if (memo) memo.size = size;
  const was = memo ? memo.groups : null, stood = memo ? memo.spots : null;
  const list = (marks || []).filter(m => m && Number.isFinite(m.x) && Number.isFinite(m.y) && m.r > 0);
  const chipR = (ms) => Math.max(...ms.map(m => (m.chip > 0 ? m.chip : 1.5 * m.r)));
  const ink = (m) => (m.ink > 0 ? m.ink : m.r);
  // Dots that would overlap by more than half, and a chip that would cover the next dot's middle, are one group.
  const groups = groupUntilApart(list.map(m => ({ key: m.key, x: m.x, y: m.y, radius: m.r, m })),
                                 (ws) => (ws.length > 1 ? chipR(ws.map(w => w.m)) : ws[0].radius),
                                 was ? (w) => was.get(w.key) : null);
  // Along one side of the map, where a ring reaching e from its middle stands whole: as near v as that allows.
  const inside = (v, lo, hi, e) => (hi - lo >= 2 * e ? Math.min(hi - e, Math.max(lo + e, v)) : (lo + hi) / 2);
  const dots = [], chips = [];
  for (const g of groups) {
    if (g.members.length < 2) { const m = g.members[0].m; dots.push({ key: m.key, m, x: m.x, y: m.y, r: m.r, leg: null }); continue; }
    const ms = orderMembers(g.members.map(w => w.m), (m) => !!m.away, (m) => String(m.label || ""));
    const c = { key: groupKey(ms.map(m => m.key)), n: ms.length, x: g.cx, y: g.cy, r: chipR(ms), ms };
    c.open = open.has(c.key);
    chips.push(c);
    if (!c.open) continue;
    // Opened: each member round the chip, far enough from the next for its dot to show whole, a line to its own spot;
    // by the map's edge, the ring and its chip move in until the ring is whole on the map.
    const rMax = Math.max(...ms.map(m => m.r));
    const R = Math.max(2.6 * c.r, ms.length * (2 * rMax + 4 * px) / (2 * Math.PI));
    if (B) { c.x = inside(c.x, B.x0, B.x1, R + rMax + px); c.y = inside(c.y, B.y0, B.y1, R + rMax + px); }
    ms.forEach((m, i) => {
      const a = -Math.PI / 2 + 2 * Math.PI * i / ms.length, x = c.x + R * Math.cos(a), y = c.y + R * Math.sin(a);
      dots.push({ key: m.key, m, x, y, r: m.r, leg: [m.x, m.y, x, y] });
    });
  }
  // The names: each beside its own dot, a closed chip's beside it, none on another, none on a dot or a chip, none on
  // what opts.over says, none past the map's edge. The plates under a dot after them, where they always were, and only
  // where that is clear.
  const over = [...dots.map(d => ({ x0: d.x - ink(d.m) - px, y0: d.y - ink(d.m) - px, x1: d.x + ink(d.m) + px, y1: d.y + ink(d.m) + px })),
                ...chips.map(c => ({ x0: c.x - c.r, y0: c.y - c.r, x1: c.x + c.r, y1: c.y + c.r })),
                ...(Array.isArray(opts.over) ? opts.over : []).map(o => (Array.isArray(o) ? { x0: o[0], y0: o[1], x1: o[2], y1: o[3] } : o))
                  .filter(o => o && [o.x0, o.y0, o.x1, o.y1].every(Number.isFinite))];
  const want = [];
  for (const d of dots) {
    const N = d.m.name;
    if (N && N.hw > 0 && N.hh > 0) want.push({ key: d.key, d, kind: "name", hw: N.hw, hh: N.hh, spots: nameSpots(d.x, d.y, ink(d.m), N.hw, N.hh, N.gap || 0) });
  }
  for (const c of chips) {
    const N = !c.open && typeof opts.chipName === "function" ? opts.chipName(c.ms) : null;
    if (N && N.text && N.hw > 0 && N.hh > 0) want.push({ key: c.key, c, kind: "chip", text: String(N.text), hw: N.hw, hh: N.hh, spots: nameSpots(c.x, c.y, c.r, N.hw, N.hh, N.gap || 0) });
  }
  for (const d of dots) {
    const U = d.m.under;
    if (U && U.hw > 0 && U.hh > 0) want.push({ key: d.key, d, kind: "under", hw: U.hw, hh: U.hh, spots: [[d.x, d.y + ink(d.m) + (U.gap || 0) + U.hh, 0]] });
  }
  if (stood) for (const N of want) N.prefer = stood.get(N.kind + "|" + N.key);
  const placed = placeNames(want, over, { bounds: B });
  const labels = [];
  want.forEach((N, n) => {
    const p = placed[n];
    if (!p.at || (N.kind === "under" && p.under > 0)) return;
    const [x, y, step] = p.at;
    if (N.kind === "chip") {
      labels.push({ key: N.key, m: null, chip: N.c, kind: "chip", text: N.text, x, y, hw: N.hw, hh: N.hh,
                    leader: step > 0 ? leaderOf(N.c.x, N.c.y, N.c.r, x, y, N.hw, N.hh) : null });
      return;
    }
    labels.push({ key: N.key, m: N.d.m, kind: N.kind, x, y, hw: N.hw, hh: N.hh,
                  leader: step > 0 ? leaderOf(N.d.x, N.d.y, ink(N.d.m), x, y, N.hw, N.hh) : null });
  });
  // What this layout drew, for the next one: which were one group, where each name stood. Only these markers' (a map
  // laid out a floor at a time keeps the other floors'); a map whose devices come and go by the thousand starts over.
  if (memo) {
    const G = memo.groups, S = memo.spots;
    if (G.size > 4096) G.clear();
    if (S.size > 4096) S.clear();
    for (const g of groups) { const id = groupKey(g.members.map(w => w.key)); for (const w of g.members) G.set(w.key, id); }
    want.forEach((N, n) => { if (placed[n].at) S.set(N.kind + "|" + N.key, placed[n].i); });
  }
  return { dots, chips, labels };
}

// ── On the page ──────────────────────────────────────────────────────────────

/** fn() each time el changes size on the page, from when it first has one (shown, or its window or panel sized):
 *  one watch per element, until it leaves the page after being on it (a drawing replaced). One made before it is put
 *  on the page waits for that (the first word of a watch can come while it is still off it). Without ResizeObserver,
 *  once on the next frame. */
export function onResize(el, fn){
  if (!el) return;
  const fns = el._psOnResize || (el._psOnResize = new Set());
  if (fns.has(fn)) return;
  fns.add(fn);
  if (typeof ResizeObserver !== "function") { if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => fn()); return; }
  if (el._psResizeObs) return;
  const ro = new ResizeObserver(() => {
    if (el.isConnected === false) {
      if (el._psWasOn) { ro.disconnect(); el._psResizeObs = null; fns.clear(); }
      return;
    }
    el._psWasOn = true;
    for (const f of [...fns]) f();
  });
  el._psResizeObs = ro;
  ro.observe(el);
}

// What a tap or a click on the Overview's maps (the Tilted map, overview.js; the Flat map, plan_viewer.js) opens: the
// thing drawn on top where it landed, the same for a mouse and a finger. The nearest marked thing round what the
// browser found there: a group's chip, a device, a receiver, a room. The maps used to ask "a receiver here?" before "a
// device here?", each its own way. A name is a box for this (hitBox): a tap between its letters is still on it, not on
// whatever lies under the gap.
const HIT_KINDS = [["data-group-key", "group"], ["data-obj-key", "device"], ["data-scanner-src", "receiver"], ["data-room", "room"]];
/** {kind: "group" | "device" | "receiver" | "room", key, el} for what a tap on `target` hits, or null. */
export function hitOf(target){
  for (let el = target; el && typeof el.hasAttribute === "function"; el = el.parentNode) {
    for (const [a, kind] of HIT_KINDS) if (el.hasAttribute(a)) return { kind, key: el.getAttribute(a), el };
  }
  return null;
}
/** An unseen box that takes a tap over a name's whole extent (x, y its middle; hw, hh half its size), drawn just
 *  under the name in the name's own group. */
export function hitBox(x, y, hw, hh){
  const v = (n) => String(+Number(n).toFixed(1));
  return `<rect data-hit-box="" x="${v(x - hw)}" y="${v(y - hh)}" width="${v(2 * hw)}" height="${v(2 * hh)}" fill="#000" fill-opacity="0"/>`;
}

/** A group's chip, drawn round (0, 0) in its own units: r its radius, font its count's size, col its colour (as the
 *  map's markers'), already escaped. Closed: a dot with how many; opened (its members round it): a dark ring with it. */
export function chipSVG(n, r, col, open, font){
  const v = (x) => String(+x.toFixed(2)), ty = v(font * 4 / 11);
  const count = (fill) => `<text y="${ty}" text-anchor="middle" font-family="system-ui,sans-serif" font-size="${v(font)}" font-weight="800" fill="${fill}">${Number(n) || 0}</text>`;
  return open
    ? `<circle r="${v(r)}" fill="#071008" stroke="${col}" stroke-width="1.5" opacity="0.95"/>` + count(col)
    : `<circle r="${v(r + font * 6 / 11)}" fill="${col}" opacity="0.16"/>`
      + `<circle r="${v(r)}" fill="${col}" stroke="#071008" stroke-width="1.5" opacity="0.97"/>` + count("#071008");
}
