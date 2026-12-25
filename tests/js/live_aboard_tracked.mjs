// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard P6, the live layer (views/live_aboard_tracked.js): tags,
// scanners and people in the house, read from a fake live snapshot, then run
// for real inside the real 3D view under the DOM shim with a stub GL.
//
//   people    the snapshot's tracked things with a place (stale, ghosts and
//             placeless ones left out); each person found through their
//             phone or tag (its device tracker, or its name), each thing
//             someone's once
//   off       both layers off: the snapshot is never read, no tag and no
//             person is drawn (a scanner with a look still stands)
//   on        Show people alone: a person with a figure as their figure,
//             one without as a soft marker; no tags, no plain scanners
//   walk      someone moving walks there (facing the way they go) on the
//             capped clock, and stops; at rest, 0 frames; far, or another
//             floor, they are there at once; with reduced motion, there at
//             once too, on no clock
//   reads     read through the host no more often than it says (and never
//             under 5 s); switched off, what was drawn goes
//   tags      Show tags & scanners alone: every tag the flat Atlas shows,
//             with no look needed, its name over it and a ring on its floor
//             as wide as its spot is unsure (its look when it has one), every
//             scanner at its own height (a plain box with no look); a tapped
//             tag says its room, when it was seen and which scanners hear it
//   both      both on: one read serves both, what is someone's is drawn as
//             them (not as a tag too); tags off again, the tags go and the
//             snapshot is read for people alone, no more often
//   names     a person drawn as a soft marker is named in the tag's pill,
//             with the name of what places them when the views name it (no
//             name twice); a figure is not named (it is them); names stand
//             beside their dots by every map's rule (live_aboard_raised.js
//             layoutNames), never up a line: a marker on one spot with a tag
//             is one chip with both names, a tap opens it and a press on the
//             name is theirs, like a tag's; a robovac's own tag is drawn as
//             the robovac, not beside it, in the tag's room
//
// usage: live_aboard_tracked.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_tracked.mjs <www/padspan-ha dir>"); process.exit(2); }
shim.install();
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};
installStubGL();

const LA = await import(pathToFileURL(join(WWW, "views", "live_aboard.js")).href);
const TR = await import(pathToFileURL(join(WWW, "views", "live_aboard_tracked.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const clone = (x) => JSON.parse(JSON.stringify(x));
const settle = async (rounds = 12) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };

let clockOff = 0, dateOff = 0;
const clock0 = performance.now();
performance.now = () => clock0 + clockOff;
// The date as the harness sets it, never the real clock's drift: the view's
// own read clock keeps a settle running all its rounds.
const date0 = Date.now();
Date.now = () => date0 + dateOff;
const shimRaf = globalThis.requestAnimationFrame;
globalThis.requestAnimationFrame = (fn) => shimRaf(() => fn(performance.now()));
const pendingFrames = () => shim.rafQueue.filter(Boolean).length;
async function later(ms, rounds = 6){ clockOff += ms; dateOff += ms; await settle(rounds); }

// ── the snapshot and the people ─────────────────────────────────────────────
const OBJ = (key, kind, x, y, more = {}) => ({ key, kind, x_m: x, y_m: y, floor_id: "main", ...more });
const SNAP = (over = {}) => ({ objects: { list: [
  OBJ("ble:keys", "ble", 2, 2, { user_label: "Keys", room: "Kitchen", age_s: 3, knn_confidence: 0.9,
    sources: [{ source: "AA:BB:CC:DD:EE:02", rssi: -80 }, { source: "AA:BB:CC:DD:EE:01", rssi: -61 }, { source: "11:22:33:44:55:66", rssi: -90 }] }),
  OBJ("irk:pixel", "private_ble", 3, 3, { private_ble_name: "Alex's Pixel", linked_entities: ["device_tracker.pixel"], ...(over.pixel || {}) }),
  OBJ("ble:watch", "ble", 6, 1, { user_label: "Jordan's watch", room: "Living", age_s: 340 }),
  OBJ("ble:found", "ibeacon", 9, 4, { identified: true }),
  OBJ("ble:stale", "ble", 1, 1, { user_label: "Old tag", _stale: true }),
  OBJ("ble:ghost", "ble", 1, 1, { user_label: "Ghost", _ghost: true }),
  OBJ("ble:nowhere", "ble", null, null, { user_label: "Nowhere" }),
  OBJ("ble:noise", "ble", 4, 4, {}),
  OBJ("phone:gps", "phone", 5, 5, { user_label: "A phone by GPS" }),
] } });
const STATES = {
  "person.alex": { state: "home", attributes: { friendly_name: "Alex", device_trackers: ["device_tracker.pixel"] } },
  "person.jordan": { state: "home", attributes: { friendly_name: "Jordan", device_trackers: ["device_tracker.jordan_watch"] } },
  "person.visitor": { state: "not_home", attributes: { friendly_name: "Visitor", device_trackers: [] } },
  "device_tracker.jordan_watch": { state: "home", attributes: { friendly_name: "Jordan's watch" } },
};

await tryCase("people: tracked things with a place; each person through their phone or tag, once", async () => {
  const t = TR.trackedOf(SNAP());
  const P = TR.peopleOf(STATES, t);
  const by = Object.fromEntries(P.map(p => [p.eid, p.at && p.at.key]));
  // Two people on one thing: the first (by id) has it.
  const twin = TR.peopleOf({ ...STATES, "person.alex2": { state: "home", attributes: { friendly_name: "G2", device_trackers: ["device_tracker.pixel"] } } }, t);
  check("people: tracked things with a place; each person through their phone or tag, once",
    t.map(o => o.key).join() === "ble:keys,irk:pixel,ble:watch,ble:found,ble:noise,phone:gps" && by["person.alex"] === "irk:pixel" && by["person.jordan"] === "ble:watch"
    && by["person.visitor"] === null && twin.filter(p => p.at && p.at.key === "irk:pixel").length === 1
    && TR.trackedOf(null).length === 0 && TR.trackedOf({ objects: {} }).length === 0, { t: t.map(o => o.key), by });
});

// ── the house and the view ──────────────────────────────────────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main" }, { id: "upper", name: "Upper" }],
  room_geometry_m: { Living: rect("main", 0, 0, 30, 10), Loft: rect("upper", 0, 0, 30, 10) },
  rf_barriers_m: [], light_positions_m: {},
  scanner_positions_m: { "AA:BB:CC:DD:EE:01": { x_m: 5, y_m: 5, z_m: 2.2, floor_id: "main" }, "AA:BB:CC:DD:EE:02": { x_m: 7, y_m: 5, z_m: 2.0, floor_id: "main" },
                         "AA:BB:CC:DD:EE:03": { x_m: 9, y_m: 5, floor_id: "main" } },
  scanners: { "AA:BB:CC:DD:EE:01": { room: "Living", floor_id: "main" }, "AA:BB:CC:DD:EE:02": { room: "Kitchen", floor_id: "main" } },
};
const LOOK = (kind, w, d, h) => ({ recipe: { kind, params: {}, colors: ["#222222"], width_m: w, depth_m: d, height_m: h }, library_id: null, submission_id: null });
const FILE = { schema: 1, pieces: {}, lights: {}, openings: {},
  devices: { "AA:BB:CC:DD:EE:01": LOOK("scanner", 0.06, 0.03, 0.09), "ble:keys": LOOK("tag", 0.04, 0.04, 0.012) },
  figures: { "person.alex": { params: { height_m: 1.8, build: "medium", hair: "short", glasses: true, hat: false,
                                          colors: { hair: "#3a2a1a", skin: "#c8956d", top: "#224466", bottom: "#333333" } }, origin: "build" } } };
let snap = SNAP(), people = null, tags = null, fetches = 0;
const P = () => ({ model: MODEL, floors: MODEL.floors, lightsByEid: {}, hidden: new Set(), topFloorIds: null, quality: "low",
  telemetry: () => {}, onTouch: () => {}, states: STATES, config: {}, bearing: 0, saveNorth: null, useApi: () => null,
  haStartedMs: 0, load: async () => ({ data: clone(FILE) }), edit: null, people, tags });
const slot = LA.liveAboardSlot("tracked");
function poll(){
  const card = document.createElement("div"), stage = document.createElement("div");
  card.appendChild(stage);
  document.body.replaceChildren(card);
  return slot.attach(stage, P());
}
const st = () => slot._state();
const item = (k) => st().tracked.find(x => x.key === k) || null;
const keysOf = () => st().tracked.map(x => x.key).sort().join();

await tryCase("off: both layers off, the snapshot is never read and no tag and no one is drawn", async () => {
  people = null; tags = null;
  poll();
  await later(10000, 60);
  const s = st();
  check("off: both layers off, the snapshot is never read and no tag and no one is drawn",
    s.profile && s.peopleReads === 0 && s.tracked.length === 1 && s.tracked[0].key === "scanner:AA:BB:CC:DD:EE:01" && !s.tracked[0].plain,
    { reads: s.peopleReads, tracked: s.tracked });
});
await tryCase("on: Show people alone: a figure, and a marker for someone with none; no tags, no plain scanners", async () => {
  people = { snapshot: () => snap };
  poll();
  await settle();
  const s = st(), sc = item("scanner:AA:BB:CC:DD:EE:01"), g = item("person.alex"), n = item("person.jordan");
  check("on: Show people alone: a figure, and a marker for someone with none; no tags, no plain scanners",
    s.tracked.length === 3 && sc && sc.at[1] > 1.9 && sc.at[1] < 2.2 && sc.at[0] === 5 && sc.at[2] === 5
    && g && !g.marker && g.at[0] === 3 && g.at[1] === 0 && g.at[2] === 3 && n && n.marker && n.at[0] === 6 && !item("person.visitor")
    && !s.tracked.some(x => x.kind === "beacon" || x.plain) && s.liveMs === 0, { tracked: s.tracked });
});
await tryCase("walk: someone moving walks there, facing the way, on the capped clock; then stops", async () => {
  snap = SNAP({ pixel: { x_m: 6, y_m: 3 } });                // three metres east
  poll();
  await settle(4);
  const start = { g: item("person.alex"), liveMs: st().liveMs }, f0 = st().frames;
  await later(1000, 12);
  const mid = item("person.alex");
  for (let i = 0; i < 30; i++) await later(100, 3);
  const end = item("person.alex"), f1 = st().frames;
  await later(20000, 12);
  check("walk: someone moving walks there, facing the way, on the capped clock; then stops",
    start.g.walking && start.liveMs === TR.WALK_MS.low && mid.at[0] > 3.2 && mid.at[0] < 5.8 && Math.abs(mid.yaw - Math.PI / 2) < 1e-3
    && !end.walking && end.at[0] === 6 && f1 - f0 >= 20 && f1 - f0 <= 42 && st().frames === f1 && st().liveMs === 0 && pendingFrames() === 0,
    { start, mid, end, frames: f1 - f0, after: st().frames - f1 });
});
// Reduced motion (the OS asks for it: live_aboard_house.js prefersStill, handed to the layer as ctx.still): placed
// where they are, as from afar, and no clock runs for them.
await tryCase("walk: with reduced motion someone moving is there at once, on no clock", async () => {
  const realMM = globalThis.matchMedia;
  globalThis.matchMedia = (q) => ({ matches: /reduce/.test(String(q)), addEventListener() {}, removeEventListener() {} });
  try {
    const before = item("person.alex"), f0 = st().frames;
    snap = SNAP({ pixel: { x_m: 3, y_m: 3 } });              // three metres back west
    poll();
    await settle(4);
    const now = { g: item("person.alex"), liveMs: st().liveMs };
    await later(5000, 12);
    const frames = st().frames - f0, rest = pendingFrames();
    snap = SNAP({ pixel: { x_m: 6, y_m: 3 } });              // back where the next case starts from, at once
    poll(); await settle(4);
    const back = item("person.alex");
    check("walk: with reduced motion someone moving is there at once, on no clock",
      before && before.at[0] === 6 && !now.g.walking && now.g.at[0] === 3 && now.liveMs === 0 && frames <= 2 && rest === 0
      && back && !back.walking && back.at[0] === 6 && st().liveMs === 0, { before, now, frames, rest, back });
  } finally { globalThis.matchMedia = realMM; }
});
// A lifelike figure walks on its legs: the stride moves on with the distance walked (never with the clock), its joints
// turn while it walks, and standing again it is as it was built. Drawn no more often than a simple one.
await tryCase("walk: a lifelike figure walks on its legs, a stride per step, and stands again", async () => {
  const was = FILE.figures["person.alex"];
  FILE.figures["person.alex"] = { params: { ...was.params, style: "lifelike", top: "tee", bottom: "shorts" }, origin: "build" };
  slot.detach(); poll(); await settle(6);
  const rest = item("person.alex").legs;
  snap = SNAP({ pixel: { x_m: 8, y_m: 3 } });                // two metres on
  poll(); await settle(4);
  const start = item("person.alex"), liveMs = st().liveMs;
  await later(900, 12);
  const mid = item("person.alex"), turned = mid.legs;
  for (let i = 0; i < 30; i++) await later(100, 3);
  const end = item("person.alex"), back = end.legs;
  check("walk: a lifelike figure walks on its legs, a stride per step, and stands again",
    !!rest && !start.marker && start.walking && liveMs === TR.WALK_MS.low && mid.walked > 0.2 && Math.abs(mid.walked - (mid.at[0] - 6)) < 0.05
    && Math.abs(turned.hips[0] - turned.hips[1]) > 0.05 && turned.y < rest.y
    && !end.walking && end.at[0] === 8 && Math.abs(end.walked - 2) < 0.3 && JSON.stringify(back) === JSON.stringify(rest) && st().liveMs === 0,
    { start, mid, end, rest, turned, back });
  FILE.figures["person.alex"] = was;
  snap = SNAP({ pixel: { x_m: 6, y_m: 3 } });
  slot.detach(); poll(); await settle(6);
});
await tryCase("walk: far away, or on another floor, they are there at once", async () => {
  snap = SNAP({ pixel: { x_m: 25, y_m: 8 } });
  poll(); await settle(4);
  const far = item("person.alex");
  snap = SNAP({ pixel: { x_m: 25, y_m: 8, floor_id: "upper" } });
  poll(); await settle(4);
  const up = item("person.alex");
  check("walk: far away, or on another floor, they are there at once",
    !far.walking && far.at[0] === 25 && !up.walking && up.floor === "upper" && up.at[1] > 2 && st().liveMs === 0, { far, up });
  snap = SNAP();
  poll(); await settle(4);
});
await tryCase("reads: through the host no more often than it says; off, what was drawn goes", async () => {
  people = { read: async () => { fetches++; return snap; }, everyMs: 8000 };
  poll(); await settle(6);
  const first = { fetches, drawn: st().tracked.length };
  for (let i = 0; i < 3; i++) { await later(2500, 6); poll(); await settle(4); }   // 7.5 s of polls
  const within = fetches;
  await later(1000, 6); poll(); await settle(4);                                  // past 8 s
  const after = fetches;
  people = null;
  poll(); await settle(4);
  const off = st().tracked.map(x => x.key);
  check("reads: through the host no more often than it says; off, what was drawn goes",
    first.fetches === 1 && first.drawn === 3 && within === 1 && after === 2 && off.length === 1 && off[0].startsWith("scanner:"),
    { first, within, after, off });
});

// ── tags and scanners ───────────────────────────────────────────────────────
await tryCase("tags: every tag the Atlas shows, no look needed, named, its ring as wide as it is unsure; every scanner at its height", async () => {
  people = null; tags = { snapshot: () => snap };
  poll(); await settle();
  await later(1000);                                       // a name that moved clear of a word has finished moving
  const s = st(), keys = item("beacon:ble:keys"), watch = item("beacon:ble:watch"), found = item("beacon:ble:found");
  const s1 = item("scanner:AA:BB:CC:DD:EE:01"), s2 = item("scanner:AA:BB:CC:DD:EE:02"), s3 = item("scanner:AA:BB:CC:DD:EE:03");
  check("tags: every tag the Atlas shows, no look needed, named, its ring as wide as it is unsure; every scanner at its height",
    keysOf() === "beacon:ble:found,beacon:ble:keys,beacon:ble:watch,scanner:AA:BB:CC:DD:EE:01,scanner:AA:BB:CC:DD:EE:02,scanner:AA:BB:CC:DD:EE:03"
    // a look where it has one (keys), a plain tag where not (watch, found), each named
    && keys && !keys.plain && keys.name === "Keys" && keys.at[0] === 2 && keys.at[2] === 2 && keys.at[1] > 0.85 && keys.at[1] < 0.9
    && watch && watch.plain && watch.name === "Jordan's watch" && watch.at[0] === 6 && Math.abs(watch.at[1] - (0.9 - 0.11)) < 0.002
    && found && found.plain && found.name === "Tag"
    // the ring: 0.3 m when sure, wider the less sure (Overview's own), on the floor
    && keys.halo === TR.haloOf(0.9) && Math.abs(keys.halo - 0.42) < 1e-9 && watch.halo === TR.HALO_M[1] && TR.haloOf(1) === TR.HALO_M[0]
    && keys.ground === 0.02 && watch.ground === 0.02
    // scanners: a look where it has one, a plain box at its own height, the map's default with none
    && s1 && !s1.plain && s2 && s2.plain && Math.abs(s2.at[1] - 1.97) < 1e-6 && s3 && s3.plain && Math.abs(s3.at[1] - 2.17) < 1e-6
    && s2.card.title === "Kitchen scanner (EE:02)" && s2.card.lines.join("|") === "In Kitchen|2.00 m above the floor"
    && s3.card.title === "Scanner AA:BB:CC:DD:EE:03" && s3.card.lines[1] === "2.20 m above the floor"
    && !s.tracked.some(x => x.kind === "person") && s.liveMs === 0,
    { tracked: s.tracked });
});
await tryCase("tags: each tag's name stands beside it by the names' layout, clear of the rest, its ring and stem on its spot; a scanner has none", async () => {
  const s = st(), ids = s.raised.items.map(x => x.id), ov = slot._raised.overlaps();
  const beacons = s.tracked.filter(x => x.kind === "beacon");
  check("tags: each tag's name stands beside it by the names' layout, clear of the rest, its ring and stem on its spot; a scanner has none",
    !ids.some(k => k.startsWith("beacon:") || k.startsWith("scanner:")) && beacons.length === 3
    && beacons.every(b => b.nameShown && b.ground === 0.02 && b.stem === true && b.at.join() === b.to.join())
    && s.raised.names.n === 3 && ov.names.pills === 3 && ov.names.count === 0 && ov.names.out.length === 0 && s.liveMs === 0,
    { ids, beacons, names: s.raised.names, ov: ov.names });
});

await tryCase("tags: a tapped tag says its room, when it was seen and which scanners hear it, strongest first", async () => {
  const keys = item("beacon:ble:keys"), watch = item("beacon:ble:watch"), found = item("beacon:ble:found");
  const at = slot._where({ trackedName: "beacon:ble:keys" }), hit = at ? slot._pick(at[0], at[1] - 4) : null;   // on its name
  check("tags: a tapped tag says its room, when it was seen and which scanners hear it, strongest first",
    keys.card.title === "Keys" && keys.card.lines.join("|") === "In Kitchen|Seen just now|Heard by: Living (EE:01), Kitchen (EE:02), Scanner 11:22:33:44:55:66"
    && watch.card.lines.join("|") === "In Living|Seen 6 min ago|No scanner hears it right now"
    && found.card.lines.join("|") === "Room not known|No scanner hears it right now"
    && TR.seenText(45) === "Seen 45 s ago" && TR.seenText(7200) === "Seen 2 h ago" && TR.seenText(null) === ""
    && hit && hit.hit === "beacon:ble:keys",
    { keys: keys.card, watch: watch.card, found: found.card, at, hit });
});
await tryCase("tags: the robot vacuum's clean so far rides in its name's pill while the backend sends it, and goes after", async () => {
  // snapshot.vacuum.progress (robot_progress.py; the owner, 2026-11-29): "Robot vacuum · 42 %" over it, sized as names are.
  const vac = { x_m: 12, y_m: 4, floor_id: "main", ts: Date.now() / 1000 };
  snap = { ...SNAP(), vacuum: { ...vac, progress: { pct: 42, source: "robot" } } };
  poll(); await settle();
  const on = item("vacuum");
  snap = { ...SNAP(), vacuum: { ...vac, progress: { pct: 140, source: "estimate" } } };
  poll(); await settle();
  const held = item("vacuum");
  snap = { ...SNAP(), vacuum: vac };
  poll(); await settle();
  const off = item("vacuum");
  snap = SNAP();
  poll(); await settle();
  check("tags: the robot vacuum's clean so far rides in its name's pill while the backend sends it, and goes after",
    on && on.name === "Robovac · 42 %" && held && held.name === "Robovac · 99 %" && off && off.name === "Robovac" && !item("vacuum"),
    { on: on && on.name, held: held && held.name, off: off && off.name });
});
await tryCase("tags: read through the host no more often than it says; off, the tags and plain scanners go and nothing is read", async () => {
  fetches = 0;
  tags = { read: async () => { fetches++; return snap; }, everyMs: 8000 };
  await later(9000, 6);
  poll(); await settle(6);
  const first = { fetches, drawn: st().tracked.length };
  for (let i = 0; i < 3; i++) { await later(2500, 6); poll(); await settle(4); }
  const within = fetches;
  await later(1000, 6); poll(); await settle(4);
  const after = fetches;
  tags = null;
  poll(); await settle(4);
  for (let i = 0; i < 4; i++) { await later(5000, 6); poll(); await settle(4); }
  const off = { keys: keysOf(), fetches };
  check("tags: read through the host no more often than it says; off, the tags and plain scanners go and nothing is read",
    first.fetches === 1 && first.drawn === 6 && within === 1 && after === 2 && off.keys === "scanner:AA:BB:CC:DD:EE:01" && off.fetches === 2,
    { first, within, after, off });
});
await tryCase("both: one read serves both; what is someone's is drawn as them, not as a tag too", async () => {
  fetches = 0;
  const reader = { read: async () => { fetches++; return snap; }, everyMs: 8000 };
  people = reader; tags = reader;
  await later(9000, 6);
  poll(); await settle(6);
  const drawn = keysOf();
  for (let i = 0; i < 3; i++) { await later(2500, 6); poll(); await settle(4); }
  const within = fetches;
  await later(1000, 6); poll(); await settle(4);
  check("both: one read serves both; what is someone's is drawn as them, not as a tag too",
    drawn === "beacon:ble:found,beacon:ble:keys,person.alex,person.jordan,scanner:AA:BB:CC:DD:EE:01,scanner:AA:BB:CC:DD:EE:02,scanner:AA:BB:CC:DD:EE:03"
    && within === 1 && fetches === 2, { drawn, within, fetches });
  people = null; tags = null;
  poll(); await settle(4);
});
// ── names: a person drawn keeps the name of what places them; a robovac's tag is the robovac ─────────────────────
// A phone or tag that is someone's is drawn as them, not as a tag (both:): over their soft marker, their name and its
// name when the views name it, in the tag's own pill, saying no name twice (a figure is them: no pill). The owner's
// house, 2026-12-23: two carried iPhones were unnamed light-blue dots on the wall.
await tryCase("names: each person drawn is named, with what places them when it is named, no name twice", async () => {
  const want = (states, carries, s = SNAP()) => TR.wantedOf({ model: MODEL, looks: {}, figures: {}, snapshot: s, states, people: true, tags: true, carries });
  const nameOf = (W, k) => { const w = W.find(x => x.key === k); return w ? w.name : undefined; };
  const plain = want(STATES, null);
  // Alex picked the keys (People & devices); Jordan's own tag is named for him; a tag named as its person.
  const picked = want(STATES, { "person.alex": ["ble:keys"] });
  const same = want({ ...STATES, "person.found": { state: "home", attributes: { friendly_name: "Found", device_trackers: [] } } }, null,
    { objects: { list: [OBJ("ble:found", "ibeacon", 9, 4, { user_label: "found" })] } });
  check("names: each person drawn is named, with what places them when it is named, no name twice",
    // the phone behind Alex is no tag the views name (no label, not identified): his name alone
    nameOf(plain, "person.alex") === "Alex" && nameOf(plain, "person.jordan") === "Jordan's watch"
    && !plain.some(w => w.key === "beacon:ble:watch")
    && nameOf(picked, "person.alex") === "Alex · Keys" && !picked.some(w => w.key === "beacon:ble:keys")
    && nameOf(same, "person.found") === "Found"
    && TR.personName({ name: "Mary Ann", at: { shown: true, label: "Mary's phone" } }) === "Mary Ann · Mary's phone"
    && TR.personName({ name: "Zoë", at: { shown: true, label: "zoë’s iPhone" } }) === "zoë’s iPhone",
    { plain: plain.map(w => [w.key, w.name]), picked: picked.map(w => [w.key, w.name]), same: same.map(w => [w.key, w.name]) });
});
await tryCase("names: drawn, a soft marker on one spot with a tag is one chip with both names; a press on it opens it, then on his name is his; a figure has none", async () => {
  // Jordan's watch where the keys are: his marker and the tag on one spot, one chip with both names (the flat maps' rule).
  const S = () => { const s = SNAP(); s.objects.list.find(o => o.key === "ble:watch").x_m = 2; s.objects.list.find(o => o.key === "ble:watch").y_m = 2; return s; };
  snap = S();
  const reader = { snapshot: () => snap };
  people = reader; tags = reader;
  poll(); await settle();
  await later(1000);                                       // what moved clear of a word has finished moving
  const s = st(), alex = item("person.alex"), jordan = item("person.jordan"), ids = s.raised.items.map(x => x.id), G = s.groups;
  // The chip is pressed; its toggle (a tap's, live_aboard_use.js) opens it round itself.
  const gAt = G[0] ? slot._where({ group: G[0].key }) : null, gHit = gAt ? slot._pick(gAt[0], gAt[1]) : null;
  const before = { jordan: { ...jordan }, nameless: !item("person.jordan").nameShown && !item("beacon:ble:keys").nameShown };
  slot._raised.toggle(G[0] && G[0].key);
  await settle();
  const opened = st(), jo = item("person.jordan"), ko = item("beacon:ble:keys");
  // A press on their name (a few px over its bottom middle) is theirs, as a press on a tag's name is the tag's.
  const nm = slot._where({ trackedName: "person.jordan" }), hit = nm ? slot._pick(nm[0], nm[1] - 4) : null;
  slot._raised.toggle(G[0] && G[0].key);
  await settle();
  const closed = st().groups;
  check("names: drawn, a soft marker on one spot with a tag is one chip with both names; a press on it opens it, then on his name is his; a figure has none",
    alex && !alex.marker && alex.name === null && !ids.includes("person.alex")
    && jordan && jordan.marker && jordan.name === "Jordan's watch" && !ids.includes("person.jordan") && !item("beacon:ble:watch")
    && jordan.at.join() === jordan.to.join() && jordan.ground === 0.015 && jordan.grouped && before.nameless
    && G.length === 1 && G[0].n === 2 && !G[0].open && /Jordan's watch/.test(G[0].words) && /Keys/.test(G[0].words) && gHit && gHit.hit === G[0].key
    && opened.groups.length === 1 && opened.groups[0].open && jo.nameShown && !jo.grouped && ko.nameShown
    && jordan.card.title === "Jordan" && hit && hit.hit === "person.jordan"
    && closed.length === 1 && !closed[0].open && s.liveMs === 0,
    { alex, jordan, ids, G, gAt, gHit, opened: opened.groups, jo, nm, hit, closed });
  people = null; tags = null;
  snap = SNAP();
  poll(); await settle(4);
});
await tryCase("names: a robovac's own tag is drawn as the robovac while it is placed, and as a tag when it is not", async () => {
  const vac = { x_m: 12, y_m: 4, floor_id: "main", ts: Date.now() / 1000 };
  const want = (s) => TR.wantedOf({ model: MODEL, looks: {}, figures: {}, snapshot: s, states: {}, people: false, tags: true });
  const riding = want({ ...SNAP(), vacuum: { ...vac, tag_key: "ble:keys" } });
  const own = want({ ...SNAP(), vacuum: vac });                          // no tag named for it: the tag stays a tag
  const gone = want({ ...SNAP(), vacuum: { ...vac, x_m: null, tag_key: "ble:keys" } });   // no spot: no robovac drawn
  const fleet = want({ ...SNAP(), vacuums: [{ ...vac, robot: "1", name: "P10" }, { ...vac, x_m: 2, robot: "2", name: "S5", tag_key: "ble:watch" }] });
  const has = (W, k) => W.some(w => w.key === k);
  check("names: a robovac's own tag is drawn as the robovac while it is placed, and as a tag when it is not",
    has(riding, "vacuum") && !has(riding, "beacon:ble:keys") && has(own, "beacon:ble:keys")
    // in its tag's room, as the words "Who is in which room" read it (map_text.js)
    && riding.find(w => w.key === "vacuum").room === "Kitchen" && !own.find(w => w.key === "vacuum").room
    && !has(gone, "vacuum") && has(gone, "beacon:ble:keys")
    && has(fleet, "vacuum:2") && !has(fleet, "beacon:ble:watch") && has(fleet, "beacon:ble:keys"),
    { riding: riding.map(w => w.key), own: own.map(w => w.key), gone: gone.map(w => w.key), fleet: fleet.map(w => w.key) });
});
// ── live: the view's own read clock (Mapping, where no poll rebuilds the card) ──
await tryCase("live: showing with Show people on, the view reads by itself every everyMs; hidden, off, or the card gone, it stops", async () => {
  fetches = 0;
  people = { read: async () => { fetches++; return snap; }, everyMs: 8000 };
  await later(9000, 6);
  poll(); await settle(6);                                     // one card, as Mapping draws it once
  const first = { fetches, clock: st().peopleClock };
  await later(4000, 6); const soon = fetches;                  // not yet everyMs
  await later(4500, 6); const one = fetches;                   // past it: read with no new card
  await later(8500, 6); const two = fetches;
  // The page hidden: no reads, and no clock left running.
  document.visibilityState = "hidden";
  await later(8500, 6); await later(8500, 6);
  const hidden = { fetches, clock: st().peopleClock };
  document.visibilityState = "visible";
  poll(); await settle(6);                                     // shown again (the next card): reads again
  const shownAgain = fetches;
  // Map picked (the view leaves): stops.
  slot.detach();
  await later(9000, 6); await later(9000, 6);
  const detached = { fetches, clock: st().peopleClock };
  poll(); await settle(6);
  const back = fetches;
  // The card gone (Mapping left): stops.
  slot.element.isConnected = false;
  await later(9000, 6); await later(9000, 6);
  const gone = { fetches, clock: st().peopleClock };
  delete slot.element.isConnected;
  // Show people switched off: never read again.
  people = null;
  poll(); await settle(6);
  await later(9000, 6); await later(9000, 6);
  const off = { fetches, clock: st().peopleClock };
  check("live: showing with Show people on, the view reads by itself every everyMs; hidden, off, or the card gone, it stops",
    first.fetches === 1 && first.clock && soon === 1 && one === 2 && two === 3 && hidden.fetches === 3 && !hidden.clock
    && shownAgain === 4 && detached.fetches === 4 && !detached.clock && back === 5 && gone.fetches === 5 && !gone.clock
    && off.fetches === 5 && !off.clock,
    { first, soon, one, two, hidden, shownAgain, detached, back, gone, off });
});
await tryCase("live: a host with its own snapshot (sample data) needs no clock: nothing is read by the view", async () => {
  fetches = 0;
  let asked = 0;
  people = { snapshot: () => { asked++; return snap; } };
  poll(); await settle(6);
  await later(9000, 6); await later(9000, 6);
  check("live: a host with its own snapshot (sample data) needs no clock: nothing is read by the view",
    asked === 1 && fetches === 0 && !st().peopleClock, { asked, fetches, clock: st().peopleClock });
  people = null;
  poll(); await settle(4);
});
LA.releaseLiveAboardSlot("tracked");
await settle();

console.log(JSON.stringify({ cases, failures }));
