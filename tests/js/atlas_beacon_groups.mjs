// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Atlas's beacons, each at its own spot (the owner, 2026-12-22: "In a large room with lots of space for individual
// location spotting of beacons, you code grabs a bunch and puts them together ... You need an in between step where
// beacons not right on top of each other still can be displayed"). Run for real through iso_lights.js buildIsoSVG,
// beaconLayout and atlas_aboard.js's tags layer, in a 10 x 9.3 m open living room and kitchen:
//
//   apart   two beacons 1.5 m apart at the Atlas's usual size are two dots with two readable names, not on each other
//   spot    two beacons on one spot are one chip with how many, at any zoom; a tap opens it into both, each named
//   zoom    two beacons 0.3 m apart: one chip zoomed out, two dots zoomed in (their size on the screen stays)
//   house   the owner's living room at 20:30 on 12-22 (four tags a few metres apart were one list): at the Atlas's usual
//           size only the two whose dots overlap on the screen are a group; the robovac and the phone are on their own
//   names   names that would meet step aside (marker_groups.js placeNames, nameSpots, leaderOf), further out with a line
//   wall    a wall's label scale makes the names as big as its room names
//   tags    the sidebar's tags (Show tags): two a step apart keep their own dots and names, the names not on each other
//
// usage: atlas_beacon_groups.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: atlas_beacon_groups.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = cases[name] === false ? false : !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; } };
const url = (...p) => pathToFileURL(join(WWW, ...p)).href;
const ISO = await import(url("views", "iso_lights.js"));
const MG = await import(url("views", "marker_groups.js"));
const AB = await import(url("views", "atlas_aboard.js"));

// One floor: an open living room and kitchen, 10 x 9.3 m, and a hall beside it.
const FLOORS = [{ id: "main", name: "Main", level: 0 }];
const MODEL = {
  floors: FLOORS,
  room_geometry_m: {
    "Living Room": { type: "poly", floor_id: "main", points_m: [[0, 0], [10, 0], [10, 9.3], [0, 9.3]] },
    Hall: { type: "poly", floor_id: "main", points_m: [[10, 0], [13, 0], [13, 4], [10, 4]] },
  },
};
const GAP = 150;
const frame = ISO.fabricFrame(MODEL, FLOORS, GAP, 0);
const Z = frame.levelOf("main");
// The Atlas's usual size: on the owner's Atlas builder at 100% (a 1600 px window) a metre of his house is 23 screen
// pixels (16.2 drawing units a metre, 1.43 pixels a unit). This house is drawn bigger in its own units: the same 23
// pixels a metre is this many pixels a unit.
const PX_PER_M = 23, USUAL = PX_PER_M / frame.scale;

const tag = (key, label, x, y) => ({ key, label, x_m: x, y_m: y, floor_id: "main" });
const draw = (beacons, ppu, opts = {}) => ISO.buildIsoSVG(MODEL, {}, new Set(), null, GAP, 0, {}, false, FLOORS, { beacons, beaconPx: ppu, ...opts });
// What a drawing shows: the groups (data-group, with their members' keys), the dots and the names by key.
const shown = (svg) => ({
  groups: [...svg.matchAll(/data-group="(\d+)" data-group-key="([^"]+)"/g)].map(m => ({ n: +m[1], key: m[2].replace(/&quot;/g, '"') })),
  dots: [...svg.matchAll(/data-beacon="([^"]+)"/g)].map(m => m[1]),
  names: [...svg.matchAll(/transform="translate\(([\d.-]+) ([\d.-]+)\) scale\(([\d.]+)\)"><text data-beacon-name="([^"]+)"[^>]*font-size="([\d.]+)"[^>]*>([^<]*)</g)]
    .map(m => ({ x: +m[1], y: +m[2], scale: +m[3], key: m[4], font: +m[5], text: m[6] })),
});
// The beacons as laid out on the floor (drawing units): the boxes of the names and dots.
const layoutOf = (beacons, ppu, opts = {}) => ISO.beaconLayout(beacons.map(b => {
  const [x, y] = frame.iso(b.x_m, b.y_m, Z);
  return { key: b.key, label: b.label, named: true, x: +x.toFixed(1), y: +y.toFixed(1), ...(b.color ? { color: b.color, room: b.room } : {}) };
}), ppu, opts);
const boxOfLabel = (n) => [n.x - n.hw, n.y - n.hh, n.x + n.hw, n.y + n.hh];
const boxOfDot = (d) => [d.x - d.r, d.y - d.r, d.x + d.r, d.y + d.r];
const hit = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
const apartNames = (L) => L.labels.every((n, i) => L.labels.every((m, j) => j <= i || !hit(boxOfLabel(n), boxOfLabel(m))))
  && L.labels.every(n => L.dots.every(d => !hit(boxOfLabel(n), boxOfDot(d))));

// ── apart ────────────────────────────────────────────────────────────────────
await tryCase("apart: two beacons 1.5 m apart at the usual size are two dots, two readable names, not on each other", async () => {
  // 1.5 m apart, side by side on the screen (along the drawing's width), long names.
  const B = [tag("a", "Utility Trailer", 4, 5), tag("b", "Nicole's iPhone", 4 + 1.06, 5 - 1.06)];
  const svg = draw(B, USUAL), S = shown(svg), L = layoutOf(B, USUAL);
  const readable = S.names.length === 2 && S.names.every(n => n.font >= 11 && Math.abs(n.scale - 1 / USUAL) < 1e-3);
  check("apart: two beacons 1.5 m apart at the usual size are two dots, two readable names, not on each other",
    S.groups.length === 0 && S.dots.length === 2 && readable && apartNames(L) && L.labels.length === 2,
    { S, labels: L.labels.map(n => [n.key, n.x, n.y, n.hw, n.hh]) });
});

await tryCase("apart: Traceback's coloured beacons too: two dots, two name plates, a room plate only where it is clear", async () => {
  const B = [{ ...tag("a", "Utility Trailer", 4, 5), color: "#f472b6", room: "Living Room" },
             { ...tag("b", "Nicole's iPhone", 4 + 1.06, 5 - 1.06), color: "#60a5fa", room: "Living Room" }];
  const svg = draw(B, USUAL), L = layoutOf(B, USUAL);
  const plates = [...svg.matchAll(/<text data-beacon-name="([^"]+)" y="4"[^>]*font-size="11"[^>]*fill="(#[0-9a-f]{6})">/g)].map(m => [m[1], m[2]]);
  const rooms = L.labels.filter(n => n.kind === "room");
  check("apart: Traceback's coloured beacons too: two dots, two name plates, a room plate only where it is clear",
    shown(svg).groups.length === 0 && shown(svg).dots.length === 2 && plates.length === 2
    && plates.some(p => p[1] === "#f472b6") && plates.some(p => p[1] === "#60a5fa") && apartNames(L) && rooms.length <= 2,
    { plates, labels: L.labels.map(n => [n.key, n.kind, n.x, n.y]) });
});

// ── spot ─────────────────────────────────────────────────────────────────────
await tryCase("spot: two beacons on one spot are one chip of 2 at any zoom; a tap opens it into both, named", async () => {
  const B = [tag("a", "Keys", 5, 5), tag("b", "Wallet", 5.03, 5.02)];
  const at = [0.5, 1, 2.5].map(k => shown(draw(B, USUAL * k)));
  const one = at.every(S => S.groups.length === 1 && S.groups[0].n === 2 && S.dots.length === 0 && S.names.length === 0);
  const key = MG.groupKey(["a", "b"]);
  const open = layoutOf(B, USUAL, { open: new Set([key]) });
  const opened = open.chips.length === 1 && open.chips[0].open && open.dots.length === 2 && open.dots.every(d => d.leg)
    && open.labels.length === 2 && apartNames(open)
    // round the chip, each dot whole beside the other
    && Math.hypot(open.dots[0].x - open.dots[1].x, open.dots[0].y - open.dots[1].y) > open.dots[0].r + open.dots[1].r;
  check("spot: two beacons on one spot are one chip of 2 at any zoom; a tap opens it into both, named", one && at[1].groups[0].key === key && opened,
    { at, open: { chips: open.chips.map(c => [c.key, c.open]), dots: open.dots.map(d => [d.key, d.x, d.y]), labels: open.labels.length } });
});

// ── zoom ─────────────────────────────────────────────────────────────────────
await tryCase("zoom: two beacons 0.3 m apart are one chip zoomed out and two dots zoomed in", async () => {
  const B = [tag("a", "Trailer tag", 6, 4), tag("b", "Pixel 8 Pro", 6.3, 4)];
  const out = shown(draw(B, USUAL * 0.4)), inn = shown(draw(B, USUAL * 2.5));
  check("zoom: two beacons 0.3 m apart are one chip zoomed out and two dots zoomed in",
    out.groups.length === 1 && out.groups[0].n === 2 && inn.groups.length === 0 && inn.dots.length === 2 && inn.names.length === 2
    && apartNames(layoutOf(B, USUAL * 2.5)), { out, inn });
});

// ── house ────────────────────────────────────────────────────────────────────
await tryCase("house: the owner's four living-room tags at the usual size: only the two whose dots overlap are a group", async () => {
  // As far apart as they were (12-22, 20:30): the trailer's tag and the Pixel 0.32 m, the robovac 1.7 m from the
  // trailer's, the phone 2.35 m from the Pixel. They were one list of four at every zoom.
  const B = [tag("trailer", "Utility Trailer", 6.644, 4.433), tag("pixel", "Pixel 8 Pro", 6.329, 4.465),
             tag("robovac", "Robovac", 7.111, 6.108), tag("phone", "Nicole's iPhone", 3.979, 4.21)];
  const S = shown(draw(B, USUAL)), L = layoutOf(B, USUAL);
  const [pt, pp] = [frame.iso(6.644, 4.433, Z), frame.iso(6.329, 4.465, Z)];
  const overlapPx = Math.hypot(pt[0] - pp[0], pt[1] - pp[1]) * USUAL < 2 * 6;     // their 6 px dots meet on the screen?
  const own = ["robovac", "phone"].every(k => S.dots.includes(k) && S.names.some(n => n.key === k))
    && !S.groups.some(g => /robovac|phone/.test(g.key));
  const pair = overlapPx ? S.groups.length === 1 && S.groups[0].key === MG.groupKey(["trailer", "pixel"])
                         : S.groups.length === 0 && S.dots.includes("trailer") && S.dots.includes("pixel");
  check("house: the owner's four living-room tags at the usual size: only the two whose dots overlap are a group",
    own && pair && apartNames(L), { overlapPx, S });
  // Twice as close in (200%): all four on their own, every name its own.
  const Z2 = shown(draw(B, USUAL * 2));
  check("house: zoomed in to 200%, all four are on their own with their names",
    Z2.groups.length === 0 && Z2.dots.length === 4 && Z2.names.length === 4 && apartNames(layoutOf(B, USUAL * 2)), Z2);
});

// ── names ────────────────────────────────────────────────────────────────────
await tryCase("names: a name steps off another's to the next side, further out with a line back to its dot", async () => {
  // placeNames: the first spot clear, else the least covered; one still to come counts at its own spot.
  const a = { spots: [[0, -10], [0, 10]], hw: 10, hh: 4 }, b = { spots: [[5, -10], [5, 10]], hw: 10, hh: 4 };
  const p = MG.placeNames([a, b], []);
  const sides = p[0].i === 1 && p[1].i === 0 && p[0].under === 0 && p[1].under === 0;
  const covered = MG.placeNames([{ spots: [[0, 0], [50, 0]], hw: 5, hh: 5 }], [{ x0: -2, y0: -2, x1: 2, y1: 2 }]);
  const zs = MG.placeNames([{ spots: [[0, 0]], hw: 5, hh: 5, z: 1 }, { spots: [[0, 0]], hw: 5, hh: 5, z: 2 }], []);
  // nameSpots: above first (where a name always stood), touching the dot; then further out; leaderOf only off it.
  const S = MG.nameSpots(100, 100, 6, 20, 7, 2);
  const above = S[0][0] === 100 && S[0][1] === 100 - 6 - 2 - 7 && S[0][2] === 0;
  const out = S.filter(s => s[2] > 0).length === 24 && S.length === 32;
  const ln = MG.leaderOf(100, 100, 6, 100, 60, 20, 7), none = MG.leaderOf(100, 100, 6, 100, 87, 20, 7);
  check("names: a name steps off another's to the next side, further out with a line back to its dot",
    sides && covered[0].i === 1 && zs.every(q => q.i === 0) && above && out
    && ln && Math.abs(ln[1] - 94) < 1e-6 && Math.abs(ln[3] - 67) < 1e-6 && none === null, { p, covered, zs, S0: S[0], ln, none });
  // Round markers touch by their circles, not their boxes: two 6-radius dots 12.7 apart on the diagonal are apart
  // (their boxes would meet), 11.3 apart they touch.
  const round = (d) => MG.groupMarks([{ key: "a", x: 0, y: 0, radius: 6, box: { l: -6, r: 6, t: -6, b: 6 } },
                                      { key: "b", x: d, y: d, radius: 6, box: { l: -6, r: 6, t: -6, b: 6 } }], 1).length;
  check("names: round dots group by their circles", round(9) === 2 && round(8) === 1, [round(9), round(8)]);
});

// ── wall ─────────────────────────────────────────────────────────────────────
await tryCase("wall: a wall's label scale makes the beacons' names as big as its room names'", async () => {
  const B = [tag("a", "Utility Trailer", 3, 3)];
  const one = layoutOf(B, USUAL), two = layoutOf(B, USUAL, { ls: 2 });
  const svg = draw(B, USUAL, { labelScale: 2 }), S = shown(svg);
  check("wall: a wall's label scale makes the beacons' names as big as its room names'",
    Math.abs(two.labels[0].hw - (one.labels[0].hw - 2 / USUAL) * 2 - 2 / USUAL) < 1e-6 && Math.abs(two.labels[0].hh - 2 * one.labels[0].hh) < 1e-6
    && S.names.length === 1 && S.names[0].font === 24, { one: one.labels[0], two: two.labels[0], S });
});

// ── tags ─────────────────────────────────────────────────────────────────────
await tryCase("tags: two tags a step apart on the sidebar keep their own dots and names, the names not on each other", async () => {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  const snap = { objects: { list: [
    { key: "ble:trailer", kind: "ble", user_label: "Utility Trailer", identified: true, x_m: 6.6, y_m: 4.4, floor_id: "main", room: "Living Room", age_s: 2, knn_confidence: 0.6, sources: [] },
    { key: "ble:pixel", kind: "ble", user_label: "Pixel 8 Pro", identified: true, x_m: 6.3, y_m: 4.45, floor_id: "main", room: "Living Room", age_s: 2, knn_confidence: 0.6, sources: [] },
  ] } };
  const L = AB.liveLayer("t-tags");
  const base = { stage: { querySelector: () => svg }, frame, frameKey: `${GAP}|0`, model: MODEL, states: {}, file: null, people: false, tags: true,
                 names: new Map(), hideNames: false, focused: () => true, outdoor: ISO.isOutdoorFloorId, home: () => document.body };
  L.draw(base, snap);
  const items = L.state().filter(i => i.kind === "beacon");
  // Each name where the layer put it: its text's x and y in the tag's own frame (9 px type, its box 6.25 each way).
  const groups = [...svg.querySelectorAll("g")].filter(g => g.getAttribute("data-live") === "beacon");
  const box = (g, it) => {
    const tx = [...g.children].find(c => c.localName === "text");
    const x = it.at[0] + Number(tx.getAttribute("x")), y = it.at[1] + Number(tx.getAttribute("y")) - 2.25, n = tx.textContent.length;
    return [x - n * 2.6 - 2.5, y - 6.25, x + n * 2.6 + 2.5, y + 6.25];
  };
  const boxes = groups.map(g => box(g, items.find(i => i.key === g.getAttribute("data-live-key"))));
  const apart = boxes.length === 2 && !hit(boxes[0], boxes[1]);
  const named = items.length === 2 && items.every(i => i.label && i.label.length > 0);
  // On a wall: the names are as big as its label scale says.
  L.draw({ ...base, labelScale: 2 }, snap);
  const big = groups.every(g => [...g.children].find(c => c.localName === "text").getAttribute("font-size") === "18");
  L.clear();
  check("tags: two tags a step apart on the sidebar keep their own dots and names, the names not on each other", apart && named && big,
    { boxes, items: items.map(i => [i.key, i.at, i.label]), big });
});

console.log(JSON.stringify({ cases, failures }));
