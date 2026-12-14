// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// One device's marker never hides another's (the owner, 2026-12-14: "One beacon should never hide another, put both
// in the label, or find a better solution"). Every map that draws devices (the Overview's Tilted map, the Flat map,
// the Atlas's beacons) used to draw each marker on its own, so two devices on one spot stacked and the one drawn
// last covered the other's name: MaschineBOX's plate sat on Nicole's iPhone in Nicole's Office.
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
// Pure: drawing units in, drawing units out; each map measures its markers and draws the group itself.

/** Markers whose boxes touch, as groups (single link: A touches B, B touches C, all three are one group).
 *  marks: [{key, x, y, box: {l, r, t, b}}], x/y the marker's anchor, box its extent round the anchor in the marker's
 *  own units (negative l and t), k how many drawing units one marker unit is (the Overview's annotation scale; 1
 *  where markers are drawn in the map's own units). Returns [{members, cx, cy}], the members in the order given,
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
  for (let i = 0; i < list.length; i++) {
    for (let j = i + 1; j < list.length; j++) {
      const a = ex[i], c = ex[j];
      if (a.l < c.r && c.l < a.r && a.t < c.b && c.t < a.b) {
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
 *  member: its own). Each round groups the groups; it stops when a round merges nothing (at most one round per mark,
 *  as every round that goes on merges at least two groups). */
export function groupUntilApart(marks, k, boxOf){
  let groups = groupMarks(marks, k);
  for (let round = 0; round < (marks || []).length; round++) {
    const units = groups.map((g, i) => ({ key: i, x: g.cx, y: g.cy, box: boxOf(g.members), g }));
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
