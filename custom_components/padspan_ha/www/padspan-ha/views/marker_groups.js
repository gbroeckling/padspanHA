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
/** Two markers made one group because their names could not be shown apart stay one while they stand within this many
 *  screen px of how they stood then (layoutMarks' crowd). */
export const CROWD_HOLD = 8;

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

/** groups ([{members}]) with those holding the two keys of each pair of joined made one, in the order of their first. */
function joinGroups(groups, joined){
  const of = new Map(), parent = groups.map((_g, i) => i);
  const find = (i) => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  groups.forEach((g, i) => { for (const m of g.members) of.set(m.key, i); });
  for (const [a, b] of joined) {
    if (!of.has(a) || !of.has(b)) continue;
    const ra = find(of.get(a)), rb = find(of.get(b));
    if (ra !== rb) parent[Math.max(ra, rb)] = Math.min(ra, rb);
  }
  const byRoot = new Map();
  groups.forEach((g, i) => { const r = find(i); if (!byRoot.has(r)) byRoot.set(r, []); byRoot.get(r).push(...g.members); });
  return [...byRoot.values()].map(members => ({ members }));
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
 *  opts.memo), or none. joined: [[key, key]] marks to be one group whatever their distance (layoutMarks: their names
 *  could not be shown apart). Each round groups the groups; it stops when a round merges nothing (at most one round per
 *  mark, as every round that goes on merges at least two groups). */
export function groupUntilApart(marks, radiusOf, lastOf, joined){
  const was = typeof lastOf === "function" ? lastOf : null;
  const spot = (g) => { const [cx, cy] = chipSpot(g.members, radiusOf(g.members)); return { members: g.members, cx, cy }; };
  let groups = groupMarks(marks, was && ((p, q) => { const a = was(p); return a !== undefined && a === was(q); }));
  if (Array.isArray(joined) && joined.length) groups = joinGroups(groups, joined);
  groups = groups.map(spot);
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
 *  is clear (one marked `late` counts nowhere until its turn); else it goes to the first of its spots that nothing in `over` is under and no other name is on, else to
 *  the spot covered least. A name still to come counts where it stood (its first spot when it stood nowhere), so two
 *  in a still crowd do not undo each other's choice poll after poll. One out on a line (step over 0: nameSpots) goes
 *  back against its marker the first time a spot there is clear: what pushed it out may have gone.
 *  opts.keep (in the same unit, 0 unless said): a name MOVES only to a spot clear by this much all round (going back
 *  against its marker too), and stays where it stood while that is plainly clear, so a spot cleared or covered by a
 *  hair from one reading to the next (a position read again a few centimetres off) sends no name back and forth.
 *  opts.slack (0 unless said): where it stood still counts as clear while what lies on it reaches no more than this
 *  far in (for names whose boxes are drawn this much inside them, so their drawing still touches nothing).
 *  opts.lines: a spot out on a line (a spot [x, y, step, mx, my, r] of nameSpots) whose line back to its marker would
 *  run over another name, a dot or anything in `over` is taken only where no spot is clear with a clean line (a line
 *  under another's name reads as that name's); a crossing is never counted as covering.
 *  Returns [{i, at, under, clear}] for each name: the spot taken (its index and [x, y]), how much is under it there (0:
 *  clear) and whether it is clear by opts.keep; a name with no spots gets {i: -1, at: null}. What is under a spot is looked up in a grid of cells about a
 *  name's size, so hundreds of names cost about what a few do. */
export function placeNames(names, over, opts = {}){
  const list = names || [];
  const obs = (over || []).filter(o => o && [o.x0, o.y0, o.x1, o.y1].every(Number.isFinite));
  const B = boxOf(opts.bounds);
  const keep = Number(opts.keep) > 0 ? Number(opts.keep) : 0, slack = Number(opts.slack) > 0 ? Number(opts.slack) : 0;
  const lines = opts.lines === true;
  const has = (N) => N && Array.isArray(N.spots) && N.spots.length > 0;
  const pref = (N) => (Number.isInteger(N.prefer) && N.prefer >= 0 && N.prefer < N.spots.length ? N.prefer : -1);
  const step = (N, i) => N.spots[i][2] || 0;
  // (A name marked late counts nowhere until its turn: it gives way to those before it, not they to it.)
  const at = list.map(N => (has(N) && !N.late ? N.spots[Math.max(0, pref(N))] : null));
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
  // grow: held against what is round it as if this much bigger all round (opts.keep, for a spot it would move to; less
  // than 0, opts.slack, where it stood); never grown against its own marker (over's key the name's), which its spots
  // stand against.
  const under = (n, N, [x, y], grow = 0) => {
    const hw = N.hw + grow, hh = N.hh + grow, x0 = x - hw, y0 = y - hh, x1 = x + hw, y1 = y + hh;
    let u = 0, onName = false;
    stamp++;
    const ob = (i) => {
      if (seen[i] === stamp) return;
      seen[i] = stamp;
      const o = obs[i], own = grow > 0 && o.key !== undefined && o.key === N.key;
      if (same(o.z, N.z)) u += own ? area(o.x0, o.y0, o.x1, o.y1, x, y, N.hw, N.hh) : area(o.x0, o.y0, o.x1, o.y1, x, y, hw, hh);
    };
    const nm = (m) => {
      if (onName || m === n || !at[m] || !same(list[m].z, N.z)) return;
      const [a0, b0, a1, b1] = nameBox(m);
      if (area(a0, b0, a1, b1, x, y, hw, hh) > TOUCH) onName = true;
    };
    if (cellsOf(x0, y0, x1, y1, (k) => { for (const i of og.get(k) || []) ob(i); for (const m of ng.get(k) || []) nm(m); })) {
      for (const i of oWide) ob(i);
      for (const m of nWide) nm(m);
    } else {
      obs.forEach((_o, i) => ob(i));
      list.forEach((_M, m) => nm(m));
    }
    // The map's edges as the rest: a spot moved to keeps keep inside them, where it stood gives slack.
    const ew = N.hw + grow, eh = N.hh + grow, ex0 = x - ew, ey0 = y - eh, ex1 = x + ew, ey1 = y + eh;
    if (B && !(ex0 >= B.x0 && ex1 <= B.x1 && ey0 >= B.y0 && ey1 <= B.y1)) u += 4 * ew * eh - area(B.x0, B.y0, B.x1, B.y1, x, y, ew, eh);
    return (u > TOUCH ? u : 0) + (onName ? 1e9 : 0);
  };
  // Does the line from spot s back to its marker run over another name, a dot or anything in `over` (its own marker's
  // box aside), or its box over another name's line? Only for spots out on a line that say where their marker is.
  const hitsBox = (ax, ay, bx, by, x0, y0, x1, y1) => {
    let t0 = 0, t1 = 1;
    const dx = bx - ax, dy = by - ay;
    for (const [pp, q] of [[-dx, ax - x0], [dx, x1 - ax], [-dy, ay - y0], [dy, y1 - ay]]) {
      if (pp === 0) { if (q < 0) return false; continue; }
      const r = q / pp;
      if (pp < 0) { if (r > t1) return false; if (r > t0) t0 = r; } else { if (r < t0) return false; if (r < t1) t1 = r; }
    }
    return t1 - t0 > 1e-9;
  };
  // A name's line back from spot s ([x, y, step, mx, my, r]): [x0, y0, x1, y1] from its marker's edge, or null.
  const lineOf = (N, s) => {
    if (!(s[2] > 0) || s.length < 6) return null;
    const [x, y, , mx, my, r] = s;
    const px = Math.max(x - N.hw, Math.min(mx, x + N.hw)), py = Math.max(y - N.hh, Math.min(my, y + N.hh)), d = Math.hypot(px - mx, py - my);
    return d > r ? [mx + (px - mx) * r / d, my + (py - my) * r / d, px, py] : null;
  };
  const crosses = (n, N, s) => {
    if (!lines) return false;
    // Its box on another name's line: a name sat on another's line reads as its end.
    const [x, y] = s;
    for (let m = 0; m < list.length; m++) {
      if (m === n || !at[m] || !same(list[m].z, N.z)) continue;
      const L = lineOf(list[m], at[m]);
      if (L && hitsBox(L[0], L[1], L[2], L[3], x - N.hw, y - N.hh, x + N.hw, y + N.hh)) return true;
    }
    const L = lineOf(N, s);
    if (!L) return false;
    const [ax, ay, px, py] = L;
    let hit = false;
    stamp++;
    const ob = (i) => {
      if (hit || seen[i] === stamp) return;
      seen[i] = stamp;
      const o = obs[i];
      if (same(o.z, N.z) && !(o.key !== undefined && o.key === N.key) && hitsBox(ax, ay, px, py, o.x0, o.y0, o.x1, o.y1)) hit = true;
    };
    const nm = (m) => {
      if (hit || m === n || !at[m] || !same(list[m].z, N.z)) return;
      const [a0, b0, a1, b1] = nameBox(m);
      if (hitsBox(ax, ay, px, py, a0, b0, a1, b1)) hit = true;
    };
    if (cellsOf(Math.min(ax, px), Math.min(ay, py), Math.max(ax, px), Math.max(ay, py), (k) => { for (const i of og.get(k) || []) ob(i); for (const m of ng.get(k) || []) nm(m); })) {
      for (const i of oWide) ob(i);
      for (const m of nWide) nm(m);
    } else {
      obs.forEach((_o, i) => ob(i));
      list.forEach((_M, m) => nm(m));
    }
    return hit;
  };
  return list.map((N, n) => {
    if (!has(N)) return { i: -1, at: null, under: 0, clear: true };
    let best = -1, least = Infinity, clear = false;
    const p = pref(N);
    if (p >= 0 && under(n, N, N.spots[p], -Math.min(slack, N.hw, N.hh)) === 0) {
      best = p; least = 0;
      // Back against its marker where that is clear by three times keep: what pushed it out has gone, not shifted.
      if (step(N, p) > 0) for (let i = 0; i < N.spots.length; i++) if (!step(N, i) && under(n, N, N.spots[i], 3 * keep) === 0) { best = i; clear = true; break; }
      if (!clear) clear = under(n, N, N.spots[best], keep) === 0;
    }
    // The first spot clear by keep; none: the first plainly clear; none: the first clear within slack (its drawing
    // inside its box still touches nothing); none: the one covered least. With opts.lines, a spot clear by keep with a
    // clean line back first, then one clear by keep whose line crosses (a margin keeps it steady), then the rest, clean
    // lines before crossing ones.
    if (best < 0) {
      let tight = -1, plain = -1, crossKeep = -1, crossPlain = -1, crossTight = -1;
      for (let i = 0; i < N.spots.length; i++) {
        const S = N.spots[i];
        if (keep && under(n, N, S, keep) === 0) {
          if (!crosses(n, N, S)) { least = 0; best = i; clear = true; break; }
          if (crossKeep < 0) crossKeep = i;
          continue;
        }
        const u = under(n, N, S);
        if (u < least) { least = u; best = i; }
        if (!u) {
          if (!crosses(n, N, S)) { if (plain < 0) plain = i; if (!keep) { clear = true; break; } }
          else if (crossPlain < 0) crossPlain = i;
          continue;
        }
        if (slack && under(n, N, S, -Math.min(slack, N.hw, N.hh)) === 0) {
          if (!crosses(n, N, S)) { if (tight < 0) tight = i; } else if (crossTight < 0) crossTight = i;
        }
      }
      if (!clear) {
        const pick = [crossKeep, plain, tight, crossPlain, crossTight].find(i => i >= 0);
        if (pick !== undefined) { best = pick; least = 0; clear = pick === crossKeep; }
      }
    }
    if (at[n]) takeName(n);
    at[n] = N.spots[best];
    putName(n);
    return { i: best, at: N.spots[best], under: least, clear };
  });
}

// Less than this (in the map's unit squared) is two boxes touching, not one on the other: a name's spot against its own
// marker comes out a hair over 0 in floating point.
const TOUCH = 1e-6;

/** {x0, y0, x1, y1} from that or [x0, y0, x1, y1]; null when it is neither. */
function boxOf(b){
  const o = Array.isArray(b) ? { x0: b[0], y0: b[1], x1: b[2], y1: b[3] } : b;
  return o && [o.x0, o.y0, o.x1, o.y1].every(Number.isFinite) && o.x1 > o.x0 && o.y1 > o.y0 ? o : null;
}

/** The spots a marker's name can stand at, best first, round a marker at (x, y) of radius r: hw, hh the name's half
 *  size, gap the space between name and marker (all in one unit). Against the marker first (above, where a name
 *  always stood, then below, right, left, and above or below to either side), then up to three steps further out
 *  each way. [x, y, step]: step 0 touches the marker; 1 to 3 stand off it (a thin line back: leaderOf), and say where
 *  the marker is, [x, y, step, mx, my, r], for placeNames' opts.lines. */
export function nameSpots(x, y, r, hw, hh, gap = 0){
  const up = r + gap + hh, side = r + gap + hw, dv = 2 * hh + Math.max(gap, hh / 2), dh = 2 * hh;
  const out = [[x, y - up, 0], [x, y + up, 0], [x + side, y, 0], [x - side, y, 0],
               [x + hw, y - up, 0], [x - hw, y - up, 0], [x + hw, y + up, 0], [x - hw, y + up, 0]];
  for (let k = 1; k <= 3; k++) {
    out.push([x, y - up - k * dv, k, x, y, r], [x, y + up + k * dv, k, x, y, r], [x + side + k * dh, y, k, x, y, r], [x - side - k * dh, y, k, x, y, r],
             [x + hw + k * dh, y - up - k * dv, k, x, y, r], [x - hw - k * dh, y - up - k * dv, k, x, y, r],
             [x + hw + k * dh, y + up + k * dv, k, x, y, r], [x - hw - k * dh, y + up + k * dv, k, x, y, r]);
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
 *    pixels, so whose px is 1 at every size, says its width on the screen), keep: a name moves only to a spot clear by
 *    this much (placeNames opts.keep; 0 unless said), slack: and stays while what lies on it reaches no further in
 *    (placeNames opts.slack; 0 unless said), lines: true, a spot whose line back runs over another's name, a dot or a
 *    word only where none is clean (placeNames opts.lines), crowd: true, markers whose names cannot be shown apart are one group too
 *    (the crowd, below; held while they stand within CROWD_HOLD px of how they stood), still: true, names of markers
 *    that stood still placed first, a moved marker's giving way (both off unless said)}.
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
    memo.groups = new Map(); memo.spots = new Map(); memo.joined = []; memo.anchors = new Map();
  }
  if (memo) memo.size = size;
  const was = memo ? memo.groups : null, stood = memo ? memo.spots : null;
  const list = (marks || []).filter(m => m && Number.isFinite(m.x) && Number.isFinite(m.y) && m.r > 0);
  const chipR = (ms) => Math.max(...ms.map(m => (m.chip > 0 ? m.chip : 1.5 * m.r)));
  const ink = (m) => (m.ink > 0 ? m.ink : m.r);
  // Along one side of the map, where a ring reaching e from its middle stands whole: as near v as that allows.
  const inside = (v, lo, hi, e) => (hi - lo >= 2 * e ? Math.min(hi - e, Math.max(lo + e, v)) : (lo + hi) / 2);
  // Markers whose names cannot be shown apart, made one group (a crowd, below): [a, b, dx, dy] (b's spot from a's when
  // they were). Held from last time while the two stand within CROWD_HOLD screen px of how they stood then (a reading a
  // few centimetres off moves nothing); one moved further, or the map zoomed or turned, and it is looked at afresh.
  const crowded = opts.crowd === true, byKey = new Map(list.map(m => [m.key, m])), hold = crowded ? CROWD_HOLD * (px || 0) : 0;
  const joined = (crowded && memo && Array.isArray(memo.joined) ? memo.joined : [])
    .filter(([a, b, dx, dy]) => byKey.has(a) && byKey.has(b) && Math.hypot(byKey.get(b).x - byKey.get(a).x - dx, byKey.get(b).y - byKey.get(a).y - dy) <= hold);
  const anchors = memo && memo.anchors instanceof Map ? memo.anchors : null, anchorsNow = new Map();
  let groups, dots, chips, want, placed;
  for (let round = 0; ; round++) {
  // Dots that would overlap by more than half, and a chip that would cover the next dot's middle, are one group.
  groups = groupUntilApart(list.map(m => ({ key: m.key, x: m.x, y: m.y, radius: m.r, m })),
                           (ws) => (ws.length > 1 ? chipR(ws.map(w => w.m)) : ws[0].radius),
                           was ? (w) => was.get(w.key) : null, joined);
  dots = []; chips = []; anchorsNow.clear();
  for (const g of groups) {
    if (g.members.length < 2) { const m = g.members[0].m; dots.push({ key: m.key, m, x: m.x, y: m.y, r: m.r, leg: null }); continue; }
    const ms = orderMembers(g.members.map(w => w.m), (m) => !!m.away, (m) => String(m.label || ""));
    const c = { key: groupKey(ms.map(m => m.key)), n: ms.length, x: g.cx, y: g.cy, r: chipR(ms), ms };
    // A chip on one of its members (their middle is under none of them: chipSpot) stays on last time's while that one
    // is within CROWD_HOLD px as near their middle as the nearest: two about as near do not swap it reading by reading.
    const mx = ms.reduce((a, m) => a + m.x, 0) / ms.length, my = ms.reduce((a, m) => a + m.y, 0) / ms.length;
    const near = Math.min(...ms.map(m => Math.hypot(m.x - mx, m.y - my))), last = anchors && ms.find(m => m.key === anchors.get(c.key));
    if (near > c.r && last && Math.hypot(last.x - mx, last.y - my) <= near + hold) { c.x = last.x; c.y = last.y; }
    if (near > c.r) anchorsNow.set(c.key, ms.reduce((b, m) => (Math.hypot(m.x - c.x, m.y - c.y) < Math.hypot(b.x - c.x, b.y - c.y) ? m : b)).key);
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
  // (Each dot and chip keyed as its name is: a name's spots stand against its own, which opts.keep's margin leaves out.)
  const over = [...dots.map(d => ({ x0: d.x - ink(d.m) - px, y0: d.y - ink(d.m) - px, x1: d.x + ink(d.m) + px, y1: d.y + ink(d.m) + px, key: d.key })),
                ...chips.map(c => ({ x0: c.x - c.r, y0: c.y - c.r, x1: c.x + c.r, y1: c.y + c.r, key: c.key })),
                ...(Array.isArray(opts.over) ? opts.over : []).map(o => (Array.isArray(o) ? { x0: o[0], y0: o[1], x1: o[2], y1: o[3] } : o))
                  .filter(o => o && [o.x0, o.y0, o.x1, o.y1].every(Number.isFinite))];
  want = [];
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
  // opts.still: the names of markers that stood still since last time (within opts.keep, else CROWD_HOLD px) are placed first and keep
  // their places; one whose marker moved is placed after them and gives way, so a phone carried across the room moves
  // its own name, not those it passes.
  if (opts.still && memo && memo.dots instanceof Map) {
    const still = Number(opts.keep) > 0 ? Number(opts.keep) : CROWD_HOLD * (px || 0);
    const moved = (k) => { const a = memo.dots.get(k), m = byKey.get(k); return !a || !m || Math.hypot(m.x - a[0], m.y - a[1]) > still; };
    for (const N of want) N.late = (N.kind === "chip" ? N.c.ms.map(m => m.key) : [N.key]).some(moved);
    want.sort((a, b) => (a.late ? 1 : 0) - (b.late ? 1 : 0));
  }
  placed = placeNames(want, over, { bounds: B, keep: opts.keep, slack: opts.slack, lines: opts.lines });
  // A crowd (the owner, 2026-12-14: "One beacon should never hide another, put both in the label"): a name or a closed
  // chip's words that found no clear spot among all its spots is one group with the marker nearest it that is not in
  // it yet (another's name or dot on the spot it took first, else any within reach of its spots), the same chip as
  // markers on one spot ("Sam's phone +2"), and the layout goes again; with no other marker in reach (only words or
  // the map's edge in its way) it stays where it is covered least. Only with opts.crowd (Live Aboard's names): the flat
  // maps keep every marker its own dot and name however crowded (the owner, 2026-12-22: "no grouping unless truly on
  // one spot"), a name with no clear spot where it is covered least.
  if (!crowded || round >= Math.min(12, list.length)) break;
  const keyOf = (N) => (N.kind === "chip" ? N.c.ms.map(m => m.key) : [N.key]);
  let more = false;
  want.forEach((N, n) => {
    if (N.kind === "under" || !placed[n].at || !(placed[n].under > 0)) return;
    const mine = keyOf(N);
    const [x, y] = placed[n].at, cx = N.kind === "chip" ? N.c.x : N.d.x, cy = N.kind === "chip" ? N.c.y : N.d.y;
    // What lies on it: another marker's name or dot (or chip); only a word or the edge: none to join.
    const box = { x0: x - N.hw, y0: y - N.hh, x1: x + N.hw, y1: y + N.hh }, hit = (o) => o.x0 < box.x1 && o.x1 > box.x0 && o.y0 < box.y1 && o.y1 > box.y0;
    const others = want.filter((M, m) => m !== n && M.kind !== "under" && placed[m].at && hit({ x0: placed[m].at[0] - M.hw, y0: placed[m].at[1] - M.hh, x1: placed[m].at[0] + M.hw, y1: placed[m].at[1] + M.hh }))
      .flatMap(keyOf);
    for (const o of over) if (o.key !== undefined && !mine.includes(o.key) && hit(o)) others.push(...(chips.find(c => c.key === o.key) ? chips.find(c => c.key === o.key).ms.map(m => m.key) : [o.key]));
    // The nearest of those in its way, else the nearest in reach of its spots.
    const reach = Math.max(...N.spots.map(q => Math.hypot(q[0] - cx, q[1] - cy))) + Math.hypot(N.hw, N.hh);
    let best = null, bd = Infinity;
    for (const m of list) {
      if (mine.includes(m.key)) continue;
      const d = Math.hypot(m.x - cx, m.y - cy);
      if (d < bd && (others.length ? others.includes(m.key) : d <= reach)) { bd = d; best = m; }
    }
    if (best) { const a = byKey.get(mine[0]); joined.push([a.key, best.key, best.x - a.x, best.y - a.y]); more = true; }
  });
  if (!more) break;
  }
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
    memo.joined = joined.slice(0, 4096);
    memo.anchors = anchorsNow;
    if (opts.still) memo.dots = new Map(list.slice(0, 4096).map(m => [m.key, [m.x, m.y]]));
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
