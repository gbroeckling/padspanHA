// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// One device's marker never hides another's (the owner, 2026-12-14: "One beacon should never hide another, put both
// in the label, or find a better solution"). Every map that draws devices (the Overview's Tilted map, the Flat map,
// the Atlas's beacons) used to draw each marker on its own, so two devices on one spot stacked and the one drawn
// last covered the other's name: MaschineBOX's plate sat on Alex's iPhone in the Office.
//
// What maps do about it (Google's and Leaflet's marker spiderfier, a count on a stack): markers that would touch
// become one GROUP, drawn as one thing at their spot:
//
//   the dots    side by side in one row round the group's middle, each still its own clickable marker
//   the plate   ONE name plate listing every member, present ones first, away ones after (the map greys them)
//
// A spiderfier fans out only when clicked; a wall screen has nobody to click, so the row is always drawn. The
// members' own spots are within a marker's size of each other, closer than the map can show apart.
//
// The Atlas's beacons go by their dots alone (iso_lights.js beaconLayerSVG, the owner, 2026-12-22): only beacons whose
// dots would overlap on the screen are a group, a chip that opens on a tap; every other one keeps its own dot, and
// the names step aside (placeNames, below).
//
// Pure: drawing units in, drawing units out; each map measures its markers and draws the group itself.

/** Markers whose boxes touch, as groups (single link: A touches B, B touches C, all three are one group).
 *  marks: [{key, x, y, box: {l, r, t, b}}], x/y the marker's anchor, box its extent round the anchor in the marker's
 *  own units (negative l and t), k how many drawing units one marker unit is (the Overview's annotation scale; 1
 *  where markers are drawn in the map's own units). A round marker can give its radius instead (in the marker's
 *  units, `radius`): two round ones touch when their circles do. Returns [{members, cx, cy}], the members in the order given,
 *  each group's middle the mean of its members' anchors; groups in the order of their first member. */
export function groupMarks(marks, k = 1){
  const list = (marks || []).filter(m => m && Number.isFinite(m.x) && Number.isFinite(m.y));
  const parent = list.map((_m, i) => i);
  const find = (i) => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const s = Number.isFinite(k) && k > 0 ? k : 1;
  const ext = (m) => {
    const b = m.box || {};
    return { l: m.x + (b.l || 0) * s, r: m.x + (b.r || 0) * s, t: m.y + (b.t || 0) * s, b: m.y + (b.b || 0) * s };
  };
  const ex = list.map(ext);
  const touch = (i, j) => {
    const p = list[i], q = list[j];
    if (p.radius > 0 && q.radius > 0) return Math.hypot(p.x - q.x, p.y - q.y) < (p.radius + q.radius) * s;
    const a = ex[i], c = ex[j];
    return a.l < c.r && c.l < a.r && a.t < c.b && c.t < a.b;
  };
  for (let i = 0; i < list.length; i++) {
    for (let j = i + 1; j < list.length; j++) {
      if (touch(i, j)) {
        const ri = find(i), rj = find(j);
        if (ri !== rj) parent[Math.max(ri, rj)] = Math.min(ri, rj);
      }
    }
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

/** groupMarks until nothing touches: a group's plate lists every member, so it is taller than any one of them and
 *  can reach a marker none of them touched. boxOf(members) is the box a group of those members is drawn with (one
 *  member: its own; {radius} for a round one, as groupMarks takes it). Each round groups the groups; it stops when a round
 *  merges nothing (at most one round per mark, as every round that goes on merges at least two groups). */
export function groupUntilApart(marks, k, boxOf){
  let groups = groupMarks(marks, k);
  for (let round = 0; round < (marks || []).length; round++) {
    const units = groups.map((g, i) => { const box = boxOf(g.members); return { key: i, x: g.cx, y: g.cy, box, radius: box && box.radius, g }; });
    const next = groupMarks(units, k);
    if (next.length === groups.length) break;
    groups = next.map(u => {
      const members = u.members.flatMap(x => x.g.members);
      return { members,
               cx: members.reduce((a, m) => a + m.x, 0) / members.length,
               cy: members.reduce((a, m) => a + m.y, 0) / members.length };
    });
  }
  return groups;
}

/** A group's members in the order the map draws them, left to right in the row and top to bottom on the plate:
 *  present before away, then by where they stand left to right (so the row keeps their own order), then by name. */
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

/** Where each name goes. names: [{spots: [[x, y], ...] (its own spot first), hw, hh (its half size), z?}], over:
 *  [{x0, y0, x1, y1, z?}] what names keep clear of (z: only names on the same z, when both say). In turn, each name
 *  goes to the first of its spots that nothing in `over` is under and no other name is on (a name still to come
 *  counts at its own spot), else to the spot covered least. Returns [{i, at, under}] for each name: the spot taken
 *  (its index and [x, y]) and how much is under it there (0: clear); a name with no spots gets {i: -1, at: null}. */
export function placeNames(names, over){
  const list = names || [], obs = over || [];
  const at = list.map(N => (N && Array.isArray(N.spots) && N.spots.length ? N.spots[0] : null));
  const same = (a, b) => a === undefined || b === undefined || a === b;
  const area = (x0, y0, x1, y1, x, y, hw, hh) =>
    Math.max(0, Math.min(x1, x + hw) - Math.max(x0, x - hw)) * Math.max(0, Math.min(y1, y + hh) - Math.max(y0, y - hh));
  return list.map((N, n) => {
    if (!at[n]) return { i: -1, at: null, under: 0 };
    const under = ([x, y]) => obs.reduce((a, o) => a + (same(o.z, N.z) ? area(o.x0, o.y0, o.x1, o.y1, x, y, N.hw, N.hh) : 0), 0)
      + (list.some((M, m) => m !== n && at[m] && same(M.z, N.z)
          && area(at[m][0] - M.hw, at[m][1] - M.hh, at[m][0] + M.hw, at[m][1] + M.hh, x, y, N.hw, N.hh) > 0) ? 1e9 : 0);
    let best = 0, least = Infinity;
    for (let i = 0; i < N.spots.length; i++) {
      const u = under(N.spots[i]);
      if (u < least) { least = u; best = i; }
      if (!u) break;
    }
    at[n] = N.spots[best];
    return { i: best, at: N.spots[best], under: least };
  });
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
