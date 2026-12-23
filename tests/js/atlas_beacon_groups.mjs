// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Atlas's beacons, each at its own spot (the owner, 2026-12-22: "In a large room with lots of space for individual
// location spotting of beacons, you code grabs a bunch and puts them together ... You need an in between step where
// beacons not right on top of each other still can be displayed(,text offset?) what you are grouping now is way too
// aggressive"). Run for real through iso_lights.js buildIsoSVG, beaconLayout and relayBeacons, lights_map.js's card and
// atlas_aboard.js's tags layer, in a 10 x 9.3 m open living room and kitchen:
//
//   apart   two beacons 1.5 m apart at the Atlas's usual size are two dots with two readable names, not on each other
//   spot    two beacons on one spot are one chip with how many and who beside it, at any zoom; a tap opens it
//   chip    who a shut chip names (the owner, 12-14: "put both in the label"): two or three, all; four or more, the
//           first and how many more; never on the chip nor on another name; with Hide codes nobody, and its hover says
//           how many only
//   zoom    two beacons 0.3 m apart: one chip zoomed out, two dots zoomed in (their size on the screen stays)
//   house   the owner's living room at 20:30 on 12-22: the trailer's tag and the Pixel 0.32 m apart are two dots with
//           their names apart at the builder's usual size (their dots overlap by less than half); one chip zoomed out
//   names   names that would meet step aside (marker_groups.js placeNames, nameSpots, leaderOf); dots are one group only
//           where one's middle is under the other
//   steady  a pair wobbling round that line poll after poll stays one chip; a name beside its dot stays on that side
//           while clear; one a crowd pushed out onto a line comes back beside its dot within a poll of the crowd going
//           (a wall is never zoomed or resized to forget it), and beside a device that moved away from it; names in
//           a still crowd settle within a few polls and then stay put
//   edge    a name by the drawing's edge stays on it; a group opened by the edge opens whole on the drawing
//   ghost   a faded floor's chips take no tap
//   guest   a guest's name keeps clear of its amber ring
//   chain   a chain's chip stands on one of its beacons, never in the middle of nowhere
//   relay   relayBeacons: a layer drawn for the size it shows at is left as it is (one layout a poll); at another size
//           laid out again, dots and all; one not on the screen yet, once it has a size; the size it measured kept in
//           the map's memo for the next poll's drawing, which is then laid out once; one watch on the host's box, which
//           lays out each new drawing in it; a tap opens a chip
//   wall    on a wall (lights_map.js's card, its --wall-ui) the dots, chips and names that much bigger on the screen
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
const LM = await import(url("views", "lights_map.js"));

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
const DOT = 6;     // a beacon's dot on the screen, in pixels (iso_lights.js BEACON_PX.r)

const tag = (key, label, x, y) => ({ key, label, x_m: x, y_m: y, floor_id: "main" });
// Each drawing with a memory of its own unless it is handed one: what a map drew last time (the STICK rule) is a
// map's own, and a case is a map of its own.
const draw = (beacons, ppu, opts = {}) => ISO.buildIsoSVG(MODEL, {}, new Set(), null, GAP, 0, {}, false, FLOORS,
  { beacons, beaconPx: ppu, beaconMemo: {}, ...opts });
const unesc = (s) => String(s).replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
// What a drawing shows: the groups (data-group, with their members' keys), the dots and the names by key, who each
// shut chip names.
const shown = (svg) => ({
  groups: [...svg.matchAll(/data-group="(\d+)" data-group-key="([^"]+)"/g)].map(m => ({ n: +m[1], key: unesc(m[2]) })),
  dots: [...svg.matchAll(/data-beacon="([^"]+)"/g)].map(m => m[1]),
  names: [...svg.matchAll(/transform="translate\(([\d.-]+) ([\d.-]+)\) scale\(([\d.]+)\)"><text data-beacon-name="([^"]+)"[^>]*font-size="([\d.]+)"[^>]*>([^<]*)</g)]
    .map(m => ({ x: +m[1], y: +m[2], scale: +m[3], key: m[4], font: +m[5], text: unesc(m[6]) })),
  chipNames: [...svg.matchAll(/<text data-group-name="([^"]+)"[^>]*>([^<]*)</g)].map(m => ({ key: unesc(m[1]), text: unesc(m[2]) })),
});
// The beacons as laid out on the floor (drawing units): the boxes of the names and dots.
const listOf = (beacons) => beacons.map(b => {
  const [x, y] = frame.iso(b.x_m, b.y_m, Z);
  return { key: b.key, label: b.label, named: b.named !== false, x: +x.toFixed(1), y: +y.toFixed(1),
           ...(b.color ? { color: b.color, room: b.room } : {}), ...(b.guest ? { guest: true } : {}) };
});
const layoutOf = (beacons, ppu, opts = {}) => ISO.beaconLayout(listOf(beacons), ppu, { memo: {}, ...opts });
const boxOfLabel = (n) => [n.x - n.hw, n.y - n.hh, n.x + n.hw, n.y + n.hh];
const boxOfDot = (d) => [d.x - d.r, d.y - d.r, d.x + d.r, d.y + d.r];
const hit = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
// No name (a chip's included) on another, on a dot or on a chip.
const apartNames = (L) => L.labels.every((n, i) => L.labels.every((m, j) => j <= i || !hit(boxOfLabel(n), boxOfLabel(m))))
  && L.labels.every(n => L.dots.every(d => !hit(boxOfLabel(n), boxOfDot(d))) && L.chips.every(c => !hit(boxOfLabel(n), boxOfDot(c))));
const screenPx = (a, b) => { const p = frame.iso(a[0], a[1], Z), q = frame.iso(b[0], b[1], Z); return Math.hypot(p[0] - q[0], p[1] - q[1]); };

// ── apart ────────────────────────────────────────────────────────────────────
await tryCase("apart: two beacons 1.5 m apart at the usual size are two dots, two readable names, not on each other", async () => {
  // 1.5 m apart, side by side on the screen (along the drawing's width), long names.
  const B = [tag("a", "Utility Trailer", 4, 5), tag("b", "Sam's iPhone", 4 + 1.06, 5 - 1.06)];
  const svg = draw(B, USUAL), S = shown(svg), L = layoutOf(B, USUAL);
  const readable = S.names.length === 2 && S.names.every(n => n.font >= 11 && Math.abs(n.scale - 1 / USUAL) < 1e-3);
  check("apart: two beacons 1.5 m apart at the usual size are two dots, two readable names, not on each other",
    S.groups.length === 0 && S.dots.length === 2 && readable && apartNames(L) && L.labels.length === 2,
    { S, labels: L.labels.map(n => [n.key, n.x, n.y, n.hw, n.hh]) });
});

await tryCase("apart: Traceback's coloured beacons too: two dots, two name plates, a room plate only where it is clear", async () => {
  const B = [{ ...tag("a", "Utility Trailer", 4, 5), color: "#f472b6", room: "Living Room" },
             { ...tag("b", "Sam's iPhone", 4 + 1.06, 5 - 1.06), color: "#60a5fa", room: "Living Room" }];
  const svg = draw(B, USUAL), L = layoutOf(B, USUAL);
  const plates = [...svg.matchAll(/<text data-beacon-name="([^"]+)" y="4"[^>]*font-size="11"[^>]*fill="(#[0-9a-f]{6})">/g)].map(m => [m[1], m[2]]);
  const rooms = L.labels.filter(n => n.kind === "room");
  check("apart: Traceback's coloured beacons too: two dots, two name plates, a room plate only where it is clear",
    shown(svg).groups.length === 0 && shown(svg).dots.length === 2 && plates.length === 2
    && plates.some(p => p[1] === "#f472b6") && plates.some(p => p[1] === "#60a5fa") && apartNames(L) && rooms.length <= 2,
    { plates, labels: L.labels.map(n => [n.key, n.kind, n.x, n.y]) });
});

// ── spot ─────────────────────────────────────────────────────────────────────
await tryCase("spot: two beacons on one spot are one chip of 2 naming both, at any zoom; a tap opens it into both, named", async () => {
  const B = [tag("a", "Keys", 5, 5), tag("b", "Wallet", 5.03, 5.02)];
  const at = [0.5, 1, 2.5].map(k => shown(draw(B, USUAL * k)));
  const key = MG.groupKey(["a", "b"]);
  const one = at.every(S => S.groups.length === 1 && S.groups[0].n === 2 && S.dots.length === 0 && S.names.length === 0
    && S.chipNames.length === 1 && S.chipNames[0].key === key && ["Keys, Wallet", "Wallet, Keys"].includes(S.chipNames[0].text));
  const open = layoutOf(B, USUAL, { open: new Set([key]) });
  const opened = open.chips.length === 1 && open.chips[0].open && open.dots.length === 2 && open.dots.every(d => d.leg)
    && open.labels.length === 2 && open.labels.every(n => n.kind === "name") && apartNames(open)
    // round the chip, each dot whole beside the other
    && Math.hypot(open.dots[0].x - open.dots[1].x, open.dots[0].y - open.dots[1].y) > open.dots[0].r + open.dots[1].r;
  check("spot: two beacons on one spot are one chip of 2 naming both, at any zoom; a tap opens it into both, named", one && at[1].groups[0].key === key && opened,
    { at, open: { chips: open.chips.map(c => [c.key, c.open]), dots: open.dots.map(d => [d.key, d.x, d.y]), labels: open.labels.map(n => n.kind) } });
});

// ── chip ─────────────────────────────────────────────────────────────────────
await tryCase("chip: a shut chip names two or three, else the first and how many more; never on the chip or another name", async () => {
  const spot = (names) => names.map((n, i) => tag("k" + i, n, 5 + i * 0.01, 5));
  const three = shown(draw(spot(["Keys", "Wallet", "Watch"]), USUAL)).chipNames;
  const fourB = spot(["Keys", "Wallet", "Watch", "Buds"]), four = shown(draw(fourB, USUAL)).chipNames;
  const firstOf = MG.orderMembers(listOf(fourB), () => false, (m) => m.label)[0].label;
  // A third beacon a step from the chip: its own name, the chip's, neither on the other nor on a dot or the chip.
  const near = [...spot(["Keys", "Wallet"]), tag("c", "Utility Trailer", 5.6, 4.6)];
  const L = layoutOf(near, USUAL), chipLab = L.labels.find(n => n.kind === "chip");
  check("chip: a shut chip names two or three, else the first and how many more; never on the chip or another name",
    three.length === 1 && three[0].text.split(", ").sort().join() === "Keys,Wallet,Watch"
    && four.length === 1 && four[0].text === `${firstOf} +3`
    && L.chips.length === 1 && !!chipLab && L.labels.some(n => n.key === "c" && n.kind === "name") && apartNames(L)
    && MG.chipLabel(["A", "B"]) === "A, B" && MG.chipLabel(["A", "B"], 3) === "A +2" && MG.chipLabel([], 2) === "",
    { three, four, firstOf, labels: L.labels.map(n => [n.key, n.kind, n.text, +n.x.toFixed(1), +n.y.toFixed(1)]) });
});

await tryCase("chip: with Hide codes a shut chip names nobody, and its hover says how many only", async () => {
  const B = [tag("a", "Keys", 5, 5), tag("b", "Wallet", 5.03, 5.02)];
  const svg = draw(B, USUAL, { hideCodes: true }), S = shown(svg);
  const say = (/data-group="2"[^>]*aria-label="([^"]*)"/.exec(svg) || [])[1], title = (/data-group="2"[^>]*><title>([^<]*)<\/title>/.exec(svg) || [])[1];
  const texts = [...svg.matchAll(/<text[^>]*>([^<]*)</g)].map(m => m[1]);
  const plain = shown(draw(B, USUAL));
  const sayPlain = (/data-group="2"[^>]*aria-label="([^"]*)"/.exec(draw(B, USUAL)) || [])[1];
  check("chip: with Hide codes a shut chip names nobody, and its hover says how many only",
    S.groups.length === 1 && S.chipNames.length === 0 && say === "2 beacons too close to show apart. Tap to show each one, or zoom in."
    && title === say && !texts.some(x => /Keys|Wallet/.test(x))
    && plain.chipNames.length === 1 && /Keys/.test(sayPlain) && /Wallet/.test(sayPlain),
    { say, title, chipNames: S.chipNames, sayPlain });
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
// As far apart as they were (12-22, 20:30): the trailer's tag and the Pixel 0.32 m, the robovac 1.7 m from the
// trailer's, the phone 2.35 m from the Pixel. They were one list of four at every zoom, then (12-22, the first round
// of this) the trailer's and the Pixel one chip at the builder's usual size: their dots touched, by less than half.
const HOUSE = [tag("trailer", "Utility Trailer", 6.644, 4.433), tag("pixel", "Pixel 8 Pro", 6.329, 4.465),
               tag("robovac", "Robovac", 7.111, 6.108), tag("phone", "Sam's iPhone", 3.979, 4.21)];
await tryCase("house: the owner's four tags at the usual size: the trailer's and the Pixel two dots, their names apart", async () => {
  const S = shown(draw(HOUSE, USUAL)), L = layoutOf(HOUSE, USUAL);
  // How far apart their dots are on the screen, against a dot's radius: more than it, so not more than half on each other.
  const px = screenPx([6.644, 4.433], [6.329, 4.465]) * USUAL;
  const own = HOUSE.every(b => S.dots.includes(b.key) && S.names.some(n => n.key === b.key));
  check("house: the owner's four tags at the usual size: the trailer's and the Pixel two dots, their names apart",
    px > DOT && px < 2 * DOT && S.groups.length === 0 && own && apartNames(L) && L.labels.filter(n => n.kind === "name").length === 4,
    { px, S, labels: L.labels.map(n => [n.key, +n.x.toFixed(1), +n.y.toFixed(1), n.leader ? "line" : ""]) });
  // Zoomed out to half, the two are on top of each other on the screen: one chip naming both; the other two their own.
  const half = shown(draw(HOUSE, USUAL / 2));
  check("house: zoomed out to half, the trailer's and the Pixel are one chip naming both; the others their own",
    half.groups.length === 1 && half.groups[0].key === MG.groupKey(["trailer", "pixel"])
    && half.chipNames.length === 1 && half.chipNames[0].text.split(", ").sort().join() === "Pixel 8 Pro,Utility Trailer"
    && ["robovac", "phone"].every(k => half.dots.includes(k)), half);
  // Twice as close in (200%): all four on their own, every name its own.
  const Z2 = shown(draw(HOUSE, USUAL * 2));
  check("house: zoomed in to 200%, all four are on their own with their names",
    Z2.groups.length === 0 && Z2.dots.length === 4 && Z2.names.length === 4 && apartNames(layoutOf(HOUSE, USUAL * 2)), Z2);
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
  // The owner's "text offset?": the names step aside, so dots are one group only where they overlap by more than half
  // (the smaller one's middle under the other): two 6 px dots 5.9 apart are one, 6.1 apart two; a 9 px chip and a
  // 6 px dot 8.9 apart one, 9.1 apart two.
  const two = (d, r1 = 6, r2 = 6) => MG.groupMarks([{ key: "a", x: 0, y: 0, radius: r1 }, { key: "b", x: d, y: 0, radius: r2 }]).length;
  const got = [two(5.9), two(6.1), two(11), two(8.9, 9, 6), two(9.1, 9, 6)];
  check("names: dots are one group only where one's middle is under the other", got.join() === "1,2,2,1,2", got);
});

// ── steady ───────────────────────────────────────────────────────────────────
await tryCase("steady: a pair wobbling round the line poll after poll stays one chip; a name stays where it stood", async () => {
  // Two 6 px dots, poll after poll, between 5.5 and 7.6 px apart: one chip from the first poll on, until they are
  // further apart than 1.3 times the line (7.8); then two, until they are on top of each other again (under 6).
  const run = (memo) => [5.5, 6.4, 5.8, 7.0, 6.2, 7.6, 8.2, 7.0, 6.5, 5.9]
    .map(d => MG.layoutMarks([{ key: "a", x: 0, y: 0, r: 6 }, { key: "b", x: d, y: 0, r: 6 }], { px: 1, ...(memo ? { memo } : {}) }).chips.length);
  const kept = run({}), blinking = run(null);
  check("steady: a pair wobbling round the line poll after poll stays one chip",
    kept.join() === "1,1,1,1,1,1,0,0,0,1" && blinking.join() === "1,0,1,0,0,0,0,0,0,1", { kept, blinking });
  // The same through the Atlas's own drawing, with the map's memory: a pair 5.5 to 7 px apart on the screen.
  const memo = {}, along = PX_PER_M;                     // screen pixels a metre along the drawing's x, at the usual size
  const pair = (px) => [tag("a", "Keys", 5, 5), tag("b", "Wallet", 5 + px / along, 5)];
  const atlas = [5.5, 6.6, 5.7, 7.0, 6.1, 7.2].map(px => shown(draw(pair(px), USUAL, { beaconMemo: memo })).groups.length);
  check("steady: the Atlas's pair wobbling round the line keeps its chip, with its memory", atlas.every(n => n === 1), atlas);
  // What a layout drew counts only at the size it drew it at: 5.5 apart, a 6 px dot's pair is one chip; the map
  // shown bigger (a screen pixel 0.8 of a unit, the dots 4.8), they are more than a radius apart and two dots, where
  // the memory of the first would have held them together (under 1.3 radii).
  const sized = {}, pairAt = (px) => MG.layoutMarks([{ key: "a", x: 0, y: 0, r: 6 * px }, { key: "b", x: 5.5, y: 0, r: 6 * px }], { px, memo: sized }).chips.length;
  const atSizes = [pairAt(1), pairAt(0.8)];
  check("steady: a layout at a size the map was not shown at holds nothing together", atSizes.join() === "1,0", atSizes);
  // A name stays where it stood while that is still clear: a's name stepped off b's (below its dot); b goes away;
  // a's stays below, where a map without a memory puts it back above.
  const mk = (key, x) => ({ key, x, y: 0, r: 6, name: { hw: 30, hh: 7, gap: 2 } });
  const nm = {}, first = MG.layoutMarks([mk("a", 0), mk("b", 20)], { px: 1, memo: nm });
  const aAt = (L) => L.labels.find(n => n.key === "a");
  const was = aAt(first), after = MG.layoutMarks([mk("a", 0), mk("b", 400)], { px: 1, memo: nm }), fresh = MG.layoutMarks([mk("a", 0), mk("b", 400)], { px: 1 });
  check("steady: a name stays where it stood while that is still clear",
    was && was.x === 0 && was.y === 15 && aAt(after).x === 0 && aAt(after).y === 15 && aAt(fresh).x === 0 && aAt(fresh).y === -15,
    { was: was && [was.x, was.y], after: [aAt(after).x, aAt(after).y], fresh: [aAt(fresh).x, aAt(fresh).y] });
  // A crowd round a's dot covers every spot against it: its name goes out on a line, and stays there poll after poll
  // while the crowd does. The crowd leaves: the next poll puts it back beside its dot (above, where a name always
  // stood), as a map with no memory would; it never stays out on its line on a wall no zoom or resize ever clears.
  // a moves away from the crowd: beside its dot where it is now.
  const at = (key, x, y) => ({ key, x, y, r: 6, name: { hw: 30, hh: 7, gap: 2 } });
  const crowd = [at("a", 0, 0), at("b", 0, -24), at("c", 0, 24), at("d", 50, 0), at("e", -50, 0),
                 at("f", 50, -24), at("g", -50, -24), at("h", 50, 24), at("i", -50, 24)];
  const xy = (n) => n && [n.x, n.y, !!n.leader];
  const cm = {}, out = aAt(MG.layoutMarks(crowd, { px: 1, memo: cm })), held = aAt(MG.layoutMarks(crowd, { px: 1, memo: cm }));
  const back = aAt(MG.layoutMarks([at("a", 0, 0)], { px: 1, memo: cm }));
  const mm = {};
  MG.layoutMarks(crowd, { px: 1, memo: mm });
  const moved = aAt(MG.layoutMarks([at("a", 400, 300), ...crowd.slice(1)], { px: 1, memo: mm }));
  check("steady: a name a crowd pushed out comes back beside its dot within a poll of the crowd going, and beside a device that moved",
    out && out.leader && held && held.leader && held.x === out.x && held.y === out.y
    && back && !back.leader && back.x === 0 && back.y === -15 && moved && !moved.leader && moved.x === 400 && moved.y === 285,
    { out: xy(out), held: xy(held), back: xy(back), moved: xy(moved) });
});

await tryCase("steady: names in a still crowd settle and stay put poll after poll", async () => {
  // Three beacons that never move, one memory: b's name is pushed out on a line by a's and c's. Each name counts the
  // others where they stood last time, so none undoes another's choice: from the second poll on every name stays put
  // (they used to swap every poll, b's name between a line out to the right and one below, c's between below and
  // further below).
  const three = [["a", 45, 20, 30], ["b", 0, 0, 20], ["c", 25, 5, 35]]
    .map(([key, x, y, hw]) => ({ key, x, y, r: 6, name: { hw, hh: 7, gap: 2 } }));
  const sig = (L) => L.labels.map(l => `${l.kind}|${l.key}@${l.x},${l.y}${l.leader ? "+line" : ""}`).join(";")
    + "#" + L.chips.map(c => c.key).join(";");
  const memo = {}, polls = [];
  for (let p = 0; p < 5; p++) polls.push(sig(MG.layoutMarks(three, { px: 1, memo, bounds: [-10, -10, 80, 60] })));
  check("steady: three still beacons, one pushed out on a line: every name the same from the second poll on",
    polls.slice(1).every(s => s === polls[1]) && /b@[^;]*\+line/.test(polls[1]), polls);
  // Many still scenes (a seeded draw, the same each run): 4 to 24 beacons, three room names, the map's edges. Each
  // settles within four polls and then stays put.
  let seed = 20261223;
  const rnd = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; };
  const unsettled = [];
  for (let s = 0; s < 300; s++) {
    const n = 4 + Math.floor(rnd() * 21), w = 60 + n * 10, h = 0.7 * w;
    const ms = Array.from({ length: n }, (_v, i) => ({ key: "k" + i, x: rnd() * w, y: rnd() * h, r: 6, name: { hw: 15 + rnd() * 30, hh: 7, gap: 2 } }));
    const over = Array.from({ length: 3 }, () => { const x = rnd() * w, y = rnd() * h; return [x - 40, y - 8, x + 40, y + 8]; });
    const sm = {}, seen = [];
    for (let p = 0; p < 8; p++) seen.push(sig(MG.layoutMarks(ms, { px: 1, memo: sm, over, bounds: [-20, -20, w + 20, h + 20] })));
    if (!seen.slice(4).every(x => x === seen[3])) unsettled.push({ scene: s, n });
  }
  check("steady: 300 still scenes each settle within four polls and stay put", unsettled.length === 0, unsettled.slice(0, 5));
});

// ── edge ─────────────────────────────────────────────────────────────────────
// ── edge ─────────────────────────────────────────────────────────────────────
await tryCase("edge: a name by the drawing's edge stays on it; a group opened by the edge opens whole on it", async () => {
  // A beacon 3 units under the top edge: its name above it would be cut off, so it goes where it is whole.
  const u = 1 / USUAL, bounds = [0, 0, 1000, 700];
  const L = ISO.beaconLayout([{ key: "a", label: "Utility Trailer", x: 500, y: 3 }], USUAL, { bounds, memo: {} });
  const n = L.labels[0], inside = (b) => b[0] >= bounds[0] && b[1] >= bounds[1] && b[2] <= bounds[2] && b[3] <= bounds[3];
  check("edge: a name by the drawing's edge stays on it", n && inside(boxOfLabel(n)) && n.y > 3, n);
  // Six on one spot 5 units from the left edge, opened: the ring moves in until every dot is on the drawing, each a
  // line back to its own spot.
  const six = Array.from({ length: 6 }, (_v, i) => ({ key: "s" + i, label: "Tag " + i, x: 5 + i * 0.01, y: 350 }));
  const key = MG.groupKey(six.map(b => b.key));
  const O = ISO.beaconLayout(six, USUAL, { bounds, open: new Set([key]), memo: {} });
  check("edge: a group opened by the edge opens whole on the drawing",
    O.chips.length === 1 && O.chips[0].open && O.dots.length === 6 && O.dots.every(d => d.leg && inside(boxOfDot(d)) && d.leg[0] < 6)
    && O.labels.every(l => inside(boxOfLabel(l))) && O.chips[0].x > 5 + 2.6 * 9 * u,
    { chip: [O.chips[0].x, O.chips[0].y], dots: O.dots.map(d => [+d.x.toFixed(1), +d.y.toFixed(1)]) });
  // The drawing hands its own edges in: its viewBox.
  const svg = draw([tag("a", "Keys", 5, 5)], USUAL);
  const vb = (/viewBox="([^"]+)"/.exec(svg) || [])[1].split(" ").map(Number);
  const data = JSON.parse(unesc((/data-beacons="([^"]*)"/.exec(svg) || [])[1]));
  check("edge: the drawing's own edges (its viewBox) are what its beacons keep inside",
    data.bounds && data.bounds.every((v, i) => Math.abs(v - [vb[0], vb[1], vb[0] + vb[2], vb[1] + vb[3]][i]) < 0.06), { vb, bounds: data.bounds });
});

// ── ghost ────────────────────────────────────────────────────────────────────
await tryCase("ghost: a faded floor's chips take no tap; the focused floor's do", async () => {
  const F2 = [{ id: "main", name: "Main", level: 0 }, { id: "up", name: "Up", level: 1 }];
  const M2 = { floors: F2, room_geometry_m: { ...MODEL.room_geometry_m,
    Loft: { type: "poly", floor_id: "up", points_m: [[0, 0], [10, 0], [10, 9.3], [0, 9.3]] } } };
  const f2 = ISO.fabricFrame(M2, F2, GAP, 0);
  const B = [tag("a", "Keys", 5, 5), tag("b", "Wallet", 5.03, 5.02), { ...tag("c", "Watch", 5, 5), floor_id: "up" }, { ...tag("d", "Buds", 5.03, 5.02), floor_id: "up" }];
  const svg = ISO.buildIsoSVG(M2, {}, new Set(), f2.levelOf("main"), GAP, 0, {}, false, F2, { beacons: B, beaconPx: USUAL, beaconMemo: {} });
  const chip = (k) => (new RegExp(`<g data-group="2" data-group-key="${MG.groupKey(k).replace(/[|]/g, "\\|")}"([^>]*)>`).exec(svg) || [])[1] || "";
  const focused = chip(["a", "b"]), ghost = chip(["c", "d"]);
  check("ghost: a faded floor's chips take no tap; the focused floor's do",
    /role="button"/.test(focused) && /pointer-events="all"/.test(focused)
    && ghost !== "" && /pointer-events="none"/.test(ghost) && !/role=|tabindex|pointer-events="all"/.test(ghost), { focused, ghost });
});

// ── guest ────────────────────────────────────────────────────────────────────
await tryCase("guest: a guest's name keeps clear of its amber ring", async () => {
  const L = layoutOf([{ ...tag("g", "Visitor's Bag", 5, 5), guest: true }], USUAL), n = L.labels[0], d = L.dots[0];
  const ring = 11.5 / USUAL;     // its ring's outer edge on the screen, 11.5 px (iso_lights.js BEACON_PX.guest)
  check("guest: a guest's name keeps clear of its amber ring", n && !hit(boxOfLabel(n), [d.x - ring, d.y - ring, d.x + ring, d.y + ring]), { n, d, ring });
});

// ── chain ────────────────────────────────────────────────────────────────────
await tryCase("chain: a chain's chip stands on one of its beacons, never in the middle of nowhere", async () => {
  // Dots 5 apart along two walls of a room, an L: one chain, whose middle is out in the room, far from all of them.
  const L1 = [...Array.from({ length: 13 }, (_v, i) => [i * 5, 0]), ...Array.from({ length: 12 }, (_v, i) => [60, 5 + i * 5])];
  const M = MG.layoutMarks(L1.map(([x, y], i) => ({ key: "l" + i, x, y, r: 6 })), { px: 1 });
  const c = M.chips[0];
  const onOne = M.chips.length === 1 && c.n === 25 && L1.some(([x, y]) => x === c.x && y === c.y);
  // Two on one spot: their chip where they both are, in their middle.
  const P = MG.layoutMarks([{ key: "a", x: 0, y: 0, r: 6 }, { key: "b", x: 2, y: 0, r: 6 }], { px: 1 });
  check("chain: a chain's chip stands on one of its beacons, never in the middle of nowhere",
    onOne && P.chips.length === 1 && P.chips[0].x === 1 && P.chips[0].y === 0 && MG.chipSpot([{ x: 0, y: 0 }, { x: 2, y: 0 }], 9).join() === "1,0",
    { chip: c && [c.x, c.y, c.n], pair: P.chips.map(q => [q.x, q.y]) });
});

// ── relay ────────────────────────────────────────────────────────────────────
// A drawing on a "screen": the shim's svg and its two beacon layers as buildIsoSVG wrote them, the layer's matrix to
// the screen given (its getScreenCTM), the svg's width given (0: not on the screen).
const NS = "http://www.w3.org/2000/svg";
function onScreen(svgStr, ppu, width = 800, root = null){
  const top = /<g data-role="beacons" data-z="(-?\d+)" data-px="([^"]+)" pointer-events="none" data-beacons="([^"]*)">/.exec(svgStr);
  const svg = document.createElementNS(NS, "svg");
  svg._w = width;
  svg.getBoundingClientRect = () => ({ x: 0, y: 0, left: 0, top: 0, right: svg._w, bottom: 600, width: svg._w, height: svg._w ? 600 : 0 });
  const dots = document.createElementNS(NS, "g");
  dots.setAttribute("data-role", "beacon-dots"); dots.setAttribute("data-z", top[1]); dots.innerHTML = "as drawn";
  const L = document.createElementNS(NS, "g");
  L.setAttribute("data-role", "beacons"); L.setAttribute("data-z", top[1]); L.setAttribute("data-px", top[2]);
  L.setAttribute("data-beacons", unesc(top[3])); L.innerHTML = "as drawn";
  svg.appendChild(dots); svg.appendChild(L);
  // Into a box of its own, or the one given (a host's, whose last drawing it replaces).
  if (root) root.replaceChildren(svg); else { root = document.createElement("div"); root.appendChild(svg); }
  const at = (p) => { L._ctm = p > 0 ? { a: p, b: 0, c: 0, d: p, e: 0, f: 0 } : null; };
  at(ppu);
  return { root, svg, dots, L, at, px: Number(top[2]) };
}
await tryCase("relay: a layer drawn for the size it shows at is left as it is; at another, laid out again, dots and all", async () => {
  const B = [tag("a", "Keys", 5, 5), tag("b", "Wallet", 5.03, 5.02), tag("c", "Utility Trailer", 2, 7)];
  // The host drew it for the size it measured last (lights_map.js passes relayBeacons' answer as opts.beaconPx).
  const S = onScreen(draw(B, USUAL), USUAL), memo = {};
  const got = ISO.relayBeacons(S.root, memo);
  const once = Math.abs(got - USUAL) < 1e-9 && S.L.innerHTML === "as drawn" && S.dots.innerHTML === "as drawn" && Math.abs(S.px - USUAL) < 1e-3;
  // Zoomed in to twice the size: laid out again, its dots under and the rest over, for that size.
  S.at(2 * USUAL);
  const got2 = ISO.relayBeacons(S.root, memo);
  const again = got2 === 2 * USUAL && S.L.innerHTML.includes('data-group="2"') && S.dots.innerHTML.includes('data-beacon="c"')
    && S.dots.innerHTML.includes(`scale(${(1 / (2 * USUAL)).toFixed(4)})`) && !S.L.innerHTML.includes('data-beacon="c"');
  // And then left as it is at that size.
  S.L.innerHTML = "kept";
  ISO.relayBeacons(S.root, memo);
  check("relay: a layer drawn for the size it shows at is left as it is; at another, laid out again, dots and all",
    once && again && S.L.innerHTML === "kept", { got, got2, px: S.px, L: S.L.innerHTML.slice(0, 120), dots: S.dots.innerHTML.slice(0, 120) });
});

await tryCase("relay: the first drawing, before the map is measured, holds no pair together where the screen shows them apart", async () => {
  // As on the owner's builder (12-22): drawn first at 1 pixel a unit, then on the screen at 1.3; two tags 5 units
  // apart are on top of each other in the first and a dot and a bit apart on the screen: two dots there.
  const dx = 5 / frame.scale, memo = {};
  const B = [tag("a", "Utility Trailer", 6, 4), tag("b", "Pixel 8 Pro", 6 + dx, 4)];
  const first = draw(B, 0, { beaconMemo: memo });
  const S = onScreen(first, 1.3);
  ISO.relayBeacons(S.root, memo);
  check("relay: the first drawing, before the map is measured, holds no pair together where the screen shows them apart",
    shown(first).groups.length === 1 && !/data-group=/.test(S.L.innerHTML) && S.dots.innerHTML.includes('data-beacon="a"') && S.dots.innerHTML.includes('data-beacon="b"'),
    { first: shown(first).groups, top: S.L.innerHTML.slice(0, 200) });
});

await tryCase("relay: a drawing not on the screen yet is laid out once it has a size, and on each resize after", async () => {
  const seen = [], RO = globalThis.ResizeObserver;
  globalThis.ResizeObserver = class { constructor(fn) { this.fn = fn; seen.push(this); } observe(el) { this.el = el; } disconnect() { this.off = true; } };
  try {
    const B = [tag("a", "Keys", 5, 5), tag("c", "Utility Trailer", 2, 7)], memo = {};
    const S = onScreen(draw(B, 1), 0, 0);
    const none = ISO.relayBeacons(S.root, memo);
    // One watch, on the host's box (which outlasts each drawing it is handed), not on the drawing.
    const watched = seen.length === 1 && seen[0].el === S.root && S.L.innerHTML === "as drawn";
    // Shown: a size, and its observer says so; the size it measured kept in the map's memo.
    S.svg._w = 800; S.at(USUAL);
    seen[0].fn([]);
    const laid = S.L.innerHTML !== "as drawn" && S.dots.innerHTML.includes(`scale(${(1 / USUAL).toFixed(4)})`) && memo.ppu === USUAL;
    // The window made smaller: the drawing with it, laid out again, and that size kept.
    S.at(USUAL / 2);
    seen[0].fn([]);
    const resized = S.dots.innerHTML.includes(`scale(${(2 / USUAL).toFixed(4)})`) && memo.ppu === USUAL / 2;
    // The next poll: the host draws for the size the memo holds (lights_map.js, Traceback: opts.beaconPx), into the
    // same box; it shows at that size, so it is laid out once, and the box's one watch is the one that follows it.
    const N = onScreen(draw(B, memo.ppu, { beaconMemo: memo }), USUAL / 2, 800, S.root);
    ISO.relayBeacons(S.root, memo);
    const once = Math.abs(N.px - USUAL / 2) < 1e-3 && N.L.innerHTML === "as drawn" && N.dots.innerHTML === "as drawn";
    N.at(USUAL);
    seen[0].fn([]);
    const followed = N.dots.innerHTML.includes(`scale(${(1 / USUAL).toFixed(4)})`) && memo.ppu === USUAL;
    check("relay: a drawing not on the screen yet is laid out once it has a size, and on each resize after",
      none === 0 && watched && laid && resized && seen.length === 1, { none, observers: seen.length, memo: memo.ppu, dots: S.dots.innerHTML.slice(0, 160) });
    check("relay: the size the box's watch measured is the next poll's, laid out once; the one watch follows each new drawing",
      once && followed && seen.length === 1, { once, followed, observers: seen.length, px: N.px, memo: memo.ppu });
  } finally { globalThis.ResizeObserver = RO; }
});

await tryCase("relay: a tap on a chip opens it into its members, a tap again shuts it", async () => {
  const B = [tag("a", "Keys", 5, 5), tag("b", "Wallet", 5.03, 5.02)];
  const S = onScreen(draw(B, USUAL), USUAL);
  ISO.relayBeacons(S.root, {});
  const key = MG.groupKey(["a", "b"]);
  const chip = { getAttribute: (a) => (a === "data-group-key" ? key : null), closest: () => chip };
  const tap = () => S.L.dispatchEvent({ type: "click", target: chip, stopPropagation() {}, preventDefault() {} });
  tap();
  const opened = S.L.innerHTML.includes("Tap to put them back together") && (S.L.innerHTML.match(/data-beacon="/g) || []).length === 2;
  tap();
  const shut = !S.L.innerHTML.includes("Tap to put them back together") && S.L.innerHTML.includes("data-group-name=");
  check("relay: a tap on a chip opens it into its members, a tap again shuts it", opened && shut, { L: S.L.innerHTML.slice(0, 300) });
});

// ── wall ─────────────────────────────────────────────────────────────────────
function el(tagName, attrs = {}, children = []){
  const n = document.createElement(tagName);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
await tryCase("wall: on a wall (the Atlas's own card, its --wall-ui) the beacons are that much bigger on the screen", async () => {
  // The sidebar Atlas's card as lights_panel.js hands it (wallUi: its wall's --wall-ui), Show beacons on.
  const B = [tag("a", "Utility Trailer", 3, 3), tag("k", "Keys", 6, 5), tag("w", "Wallet", 6.01, 5)];
  const stageOf = (extra) => {
    const host = { el, view: { floorGap: GAP, horizGap: 0, focusIdx: 0, zoom: 1 }, floors: FLOORS, model: MODEL, byRoom: {}, hiddenEids: new Set(),
      lightsByEid: {}, lightsLoading: false, tier: "pro", layoutV2: true, displayMode: true, saveView: async () => {}, onHexesBuilt() {},
      showBeacons: true, beacons: B, wallUi: () => 2.5, ...extra };
    const c = LM.buildLightsMapCard(host);
    const stage = c._all().find(n => n.className === "lv-stage");
    return stage ? stage.innerHTML : "";
  };
  const wall = stageOf({ wall: true }), desk = stageOf({ wall: false });
  const scaleOf = (svg, re) => Number((re.exec(svg) || [])[1]);
  const dotW = scaleOf(wall, /data-beacon="a" transform="translate\([^)]*\) scale\(([\d.]+)\)"/), dotD = scaleOf(desk, /data-beacon="a" transform="translate\([^)]*\) scale\(([\d.]+)\)"/);
  const nameW = scaleOf(wall, /scale\(([\d.]+)\)"><text data-beacon-name="a"/), nameD = scaleOf(desk, /scale\(([\d.]+)\)"><text data-beacon-name="a"/);
  const chipW = scaleOf(wall, /data-group="2"[^>]* scale\(([\d.]+)\)"/), chipD = scaleOf(desk, /data-group="2"[^>]* scale\(([\d.]+)\)"/);
  const chipNameW = shown(wall).chipNames;
  check("wall: on a wall (the Atlas's own card, its --wall-ui) the beacons are that much bigger on the screen",
    dotD > 0 && Math.abs(dotW / dotD - 2.5) < 0.01 && Math.abs(nameW / nameD - 2.5) < 0.01 && Math.abs(chipW / chipD - 2.5) < 0.01
    && chipNameW.length === 1 && chipNameW[0].text.split(", ").sort().join() === "Keys,Wallet",
    { dotW, dotD, nameW, nameD, chipW, chipD, chipNameW });
});

// ── tags ─────────────────────────────────────────────────────────────────────
await tryCase("tags: two tags a step apart on the sidebar keep their own dots and names, the names not on each other", async () => {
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
