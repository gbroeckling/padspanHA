// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The owner's four graphics pieces and the robot's floors (2026-12-13), under
// the DOM shim with a stub GL:
//
//   tone      Classic's roll-off: lit surfaces through Neutral tone mapping,
//             names and glows not; off puts the renderer and them back
//   gloss     a room's floor gets its gloss (a material's, a plain floor's,
//             none outdoors), the tiles' material eases its roughness by it
//   doors     the ways from room to room (a door, a doorway, an opening; a
//             shared wall's middle where none is drawn); the way through them
//   robot     the robot's doors land on the floor's walls as doorways and
//             openings, an opening a doorway as high as the room, drawn with
//             no wall over it; specks, doubles and drawn ones left out
//   seats     the seats of sofas, chairs and benches; sitting and idle poses
//   walk      in the view: through the door into the next room; stood still
//             two reads by a sofa, they sit; placed off, they get up and go
//   floor     a room's floor colour read and drawn
//
// usage: gfx_four.mjs <www/padspan-ha dir>   → one JSON line {cases, failures}

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: gfx_four.mjs <www/padspan-ha dir>"); process.exit(2); }
shim.install();
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};
installStubGL();
const url = (...p) => pathToFileURL(join(WWW, ...p)).href;
const THREE = await import(url("vendor", "three", "three.module.min.js"));
const LA = await import(url("views", "live_aboard.js"));
const TR = await import(url("views", "live_aboard_tracked.js"));
const TONE = await import(url("views", "view_tone.js"));
const D = await import(url("views", "live_aboard_draft.js"));
const H = await import(url("views", "live_aboard_house.js"));
const PC = await import(url("views", "live_aboard_pieces.js"));
const FU = await import(url("views", "live_aboard_furniture.js"));
const FIN = await import(url("views", "live_aboard_finish.js"));
const RL = await import(url("views", "robovac_link.js"));
const IM = await import(url("views", "live_aboard_import.js"));

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const settle = async (rounds = 12) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };
const inPoly = H.inPoly;
const R = (x0, y0, x1, y1) => ({ pts: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });

// ── tone ────────────────────────────────────────────────────────────────────
await tryCase("tone: Classic's roll-off, lit surfaces only, and all put back", async () => {
  const scene = new THREE.Scene();
  const renderer = { toneMapping: THREE.NoToneMapping, toneMappingExposure: 1 };
  const name = new THREE.Sprite(new THREE.SpriteMaterial()), wall = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial());
  scene.add(name, wall);
  const r = TONE.createRollOff({ THREE, renderer, scene });
  r.prepare();
  const on = renderer.toneMapping === THREE.NeutralToneMapping && renderer.toneMappingExposure === TONE.CLASSIC_ROLLOFF.exposure
    && name.material.toneMapped === false && wall.material.toneMapped === true && r.state().on;
  r.dispose();
  check("tone: Classic's roll-off, lit surfaces only, and all put back",
    on && renderer.toneMapping === THREE.NoToneMapping && renderer.toneMappingExposure === 1 && name.material.toneMapped === true,
    { on, tm: renderer.toneMapping });
});

// ── gloss ───────────────────────────────────────────────────────────────────
await tryCase("gloss: each floor material's gloss, carpet matte, tile the shiniest", async () => {
  const g = Object.fromEntries(Object.entries(FIN.MATERIALS).map(([k, m]) => [k, m.gloss]));
  check("gloss: each floor material's gloss, carpet matte, tile the shiniest",
    FIN.FLOOR_MATERIALS.every(k => typeof g[k] === "number" && g[k] >= 0 && g[k] <= 1) && g.carpet === 0 && g.tile === 1
    && Math.max(...Object.values(g)) === g.tile && LA.FLOOR_GLOSS_R > 0 && LA.FLOOR_GLOSS_R < 0.5 && LA.PLAIN_GLOSS > 0 && LA.PLAIN_GLOSS < 1, g);
});

// ── doors ───────────────────────────────────────────────────────────────────
// Three rooms: A | B side by side with a door between them, C along both with only shared walls.
const ROOMS = [R(0, 0, 4, 4), R(4, 0, 8, 4), R(0, 4, 8, 8)];
const WALLS = [
  { x0: 4, y0: 0, x1: 4, y1: 3, nx: -1, ny: 0, kind: "wall", shared: true },
  { x0: 4, y0: 3, x1: 4, y1: 3.9, nx: -1, ny: 0, kind: "door" },
  { x0: 0, y0: 4, x1: 4, y1: 4, nx: 0, ny: -1, kind: "wall", shared: true },
  { x0: 4, y0: 4, x1: 8, y1: 4, nx: 0, ny: -1, kind: "wall", shared: true },
];
await tryCase("doors: through the door between two rooms; a shared wall's middle where none is drawn", async () => {
  const L = TR.doorLinks(ROOMS, WALLS, inPoly);
  const ab = TR.doorRoute(ROOMS, L, [1, 1], [7, 1], inPoly), ac = TR.doorRoute(ROOMS, L, [1, 1], [2, 7], inPoly);
  const same = TR.doorRoute(ROOMS, L, [1, 1], [3, 3], inPoly), out = TR.doorRoute(ROOMS, L, [1, 1], [20, 20], inPoly);
  // An open edge (an opening) between A and C, longer way round than the plain wall but drawn: it wins.
  const L2 = TR.doorLinks(ROOMS, [...WALLS, { x0: 0, y0: 4, x1: 1.5, y1: 4, nx: 0, ny: -1, kind: "open" }], inPoly);
  const viaOpen = TR.doorRoute(ROOMS, L2, [3.5, 1], [2, 7], inPoly);
  check("doors: through the door between two rooms; a shared wall's middle where none is drawn",
    L.length === 3 && JSON.stringify(ab) === "[[3.6,3.45],[4.4,3.45]]" && JSON.stringify(ac) === "[[2,3.6],[2,4.4]]"
    && same.length === 0 && out.length === 0 && viaOpen.length === 2 && viaOpen[0][0] === 0.75 && TR.NO_DOOR_COST_M > 0,
    { L, ab, ac, viaOpen });
});

// ── robot ───────────────────────────────────────────────────────────────────
await tryCase("robot: its doors placed as a file's are; a narrow one a door wide, a wide one an opening; specks and doubles left out", async () => {
  const toM = [0.001, 0, 0, 0, 0.001, 0];
  const rm = (x0, y0, x1, y1) => ({ type: "poly", floor_id: "main", points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
  const model = { floors: [{ id: "main", name: "Main" }], room_geometry_m: { A: rm(0, 0, 5, 4), B: rm(5, 0, 10, 4), C: rm(0, 4, 10, 8) }, rf_barriers_m: [] };
  const W = IM.wallsOf(IM.readingOf(model, { data: {} }), "main"), taken = new Map();
  // A 0.5 m gap (widened to a door), a door 0.15 m off its wall, a 3 m opening, a 0.1 m speck, the first one again.
  const doors = [[5000, 1000, 5000, 1500], [5150, 2000, 5150, 2850], [1000, 4100, 4000, 4100], [7000, 4000, 7100, 4000], [5010, 1020, 5010, 1480]];
  const ins = D.robotDoorsIn(doors, toM);
  const placed = ins.map(dr => IM.placeOpening({ kind: "doorway", a_m: dr.a_m, b_m: dr.b_m, head_m: D.DOOR_HEAD_M }, W, taken)).filter(r => r && r.rec);
  const widths = placed.map(r => Math.round(r.width * 100) / 100);
  const opening = { ...placed[2].rec, head_m: D.ROBOT_OPENING_HEAD_M };
  // Drawn: a doorway as high as a door has the wall over it; an opening none (wallElements).
  const pc = (head) => ({ x0: 0, y0: 0, x1: 2, y1: 0, kind: "doorway", head_m: head, thick: 0.12, cls: "int" });
  const over = (els) => els.filter(e => e.z0 > 1).length;
  const parsed = RL.parseMapData({ size: [0, 0, 0, 0, 10, 10, 50], data: { 1: [0, 0, 1] }, doors: [[1, 2, 3, 4, 1, 2, 3, 4, 0, 9, 0], ["x"]] });
  check("robot: its doors placed as a file's are; a narrow one a door wide, a wide one an opening; specks and doubles left out",
    ins.length === 4 && Math.abs(ins[0].width_m - D.DOOR_MIN_M) < 0.01 && placed.length === 3 && widths[0] >= D.DOOR_MIN_M && Math.abs(widths[1] - 0.85) < 0.01
    && Math.abs(widths[2] - 3) < 0.01 && placed.every(r => r.rec.a_m[0] === r.rec.b_m[0] ? r.rec.a_m[0] === 5 : r.rec.a_m[1] === 4)
    && D.isOpening(opening) && !D.isOpening(placed[0].rec) && D.addedOf(D.newOpeningId("doorway"), opening).kind === "doorway"
    && over(H.wallElements(pc(D.DOOR_HEAD_M), 2.65)) === 1 && over(H.wallElements(pc(D.ROBOT_OPENING_HEAD_M), 2.65)) === 0
    && D.robotDoorsIn(doors, null).length === 0 && parsed && JSON.stringify(parsed.doors) === "[[1,2,3,4]]",
    { ins, widths, recs: placed.map(r => [r.rec.a_m, r.rec.b_m]) });
});

// ── seats ───────────────────────────────────────────────────────────────────
await tryCase("seats: a three-seat sofa three places facing its front, a chair one, a table none; sitting and idle poses", async () => {
  const sofa = { id: "fur_00000001", floor_id: "main", x_m: 5, y_m: 5, z_m: 0, rotation: 0, recipe: { kind: "sofa", params: { seats: 3 }, width_m: 2.1, depth_m: 0.9, height_m: 0.85 } };
  const chair = { id: "fur_00000002", floor_id: "main", x_m: 1, y_m: 1, z_m: 0, rotation: 90, recipe: { kind: "chair", params: { style: "dining" }, width_m: 0.45, depth_m: 0.5, height_m: 0.9 } };
  const table = { id: "fur_00000003", floor_id: "main", x_m: 2, y_m: 2, rotation: 0, recipe: { kind: "table", params: {}, width_m: 1.6, depth_m: 0.9, height_m: 0.75 } };
  const up = { ...chair, id: "fur_00000004", floor_id: "upper" };
  const S = PC.seatSpots({ a: sofa, b: chair, c: table, d: up }, "main");
  const sofaS = S.filter(s => s.key.startsWith("fur_00000001")), chairS = S.filter(s => s.key.startsWith("fur_00000002"));
  const g = FU.buildFigure(THREE, { style: "lifelike", height_m: 1.75 }, { quality: "low" }), J = g.userData.parts.joints;
  FU.poseFigureSit(g, 0.46, 1);
  const sat = { y: J.body.position.y, hip: J.legs[0].hip.rotation.x, knee: J.legs[0].knee.rotation.x };
  FU.poseFigureSit(g, 0.46, 0);
  const stood = { y: J.body.position.y, hip: J.legs[0].hip.rotation.x };
  FU.poseFigureIdle(g, "look_r", 0.5);
  const look = J.head.rotation.y;
  FU.poseFigureIdle(g, "look_r", 1);
  check("seats: a three-seat sofa three places facing its front, a chair one, a table none; sitting and idle poses",
    S.length === 4 && sofaS.length === 3 && chairS.length === 1 && sofaS.every(s => s.fy === 1 && s.z > 0.4 && s.z < 0.5 && s.y > 5)
    && Math.abs(sofaS[0].x - 4.3) < 0.01 && Math.abs(chairS[0].fx + 1) < 1e-9
    && sat.y < 0.6 && sat.y > 0.46 && sat.hip < -1 && sat.knee > 1 && Math.abs(stood.y - J.y0) < 1e-9 && Math.abs(stood.hip) < 0.05
    && look > 0.4 && Math.abs(J.head.rotation.y) < 1e-9 && FU.poseFigureSit(new THREE.Group(), 0.46, 1) === false,
    { S, sat, stood, look });
});

// ── walk (in the view) ──────────────────────────────────────────────────────
let clockOff = 0;
const clock0 = performance.now();
performance.now = () => clock0 + clockOff;
const shimRaf = globalThis.requestAnimationFrame;
globalThis.requestAnimationFrame = (fn) => shimRaf(() => fn(performance.now()));
async function later(ms, rounds = 6){ clockOff += ms; await settle(rounds); }
const rect = (x0, y0, x1, y1) => ({ type: "poly", floor_id: "main", points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = { floors: [{ id: "main", name: "Main" }], room_geometry_m: { West: rect(0, 0, 5, 5), East: rect(5, 0, 10, 5) }, rf_barriers_m: [], light_positions_m: {} };
const FILE = { schema: 1, lights: {}, devices: {}, rooms: {}, floors: {},
  openings: { doorway_0000000a: { kind: "doorway", floor_id: "main", a_m: [5, 3.6], b_m: [5, 4.5], head_m: 2.03 } },
  pieces: { fur_0000000b: { id: "fur_0000000b", floor_id: "main", x_m: 8, y_m: 1.2, z_m: 0, rotation: 0, origin: "build",
    recipe: { kind: "sofa", params: { seats: 2 }, colors: ["#666666"], width_m: 1.6, depth_m: 0.9, height_m: 0.85 } } },
  figures: { "person.alex": { params: { style: "lifelike", height_m: 1.75 }, origin: "build" } } };
const STATES = { "person.alex": { state: "home", attributes: { friendly_name: "Alex", device_trackers: ["device_tracker.pixel"] } } };
let at = [2, 1], held = null;
// A new read of the live map each time, or (held) the same read handed over again, as a view update between reads does.
const snap = () => held || ({ objects: { list: [{ key: "irk:pixel", kind: "private_ble", x_m: at[0], y_m: at[1], floor_id: "main", linked_entities: ["device_tracker.pixel"] }] } });
const P = () => ({ model: MODEL, floors: MODEL.floors, lightsByEid: {}, hidden: new Set(), topFloorIds: null, quality: "low",
  telemetry: () => {}, onTouch: () => {}, states: STATES, config: {}, bearing: 0, saveNorth: null, useApi: () => null,
  haStartedMs: 0, load: async () => ({ data: JSON.parse(JSON.stringify(FILE)) }), edit: null, people: { snapshot: snap }, tags: null });
const slot = LA.liveAboardSlot("gfx4");
function poll(){
  const card = document.createElement("div"), stage = document.createElement("div");
  card.appendChild(stage);
  document.body.replaceChildren(card);
  return slot.attach(stage, P());
}
const me = () => slot._state().tracked.find(x => x.key === "person.alex") || null;
await tryCase("walk: into the next room through its door; two reads by a sofa and they sit; placed off, they get up and go", async () => {
  poll(); await settle(20); await later(200, 10);
  at = [8, 2.3];                                          // across the wall, in front of the sofa
  poll(); await settle(8);
  const going = me();
  for (let i = 0; i < 80 && me().walking; i++) await later(100, 3);
  const there = me();
  poll(); await settle(6); poll(); await settle(6);          // two more reads in the same spot: a seat is looked for
  for (let i = 0; i < 40 && me().mode !== "seated"; i++) await later(100, 3);
  const seated = me(), liveSeated = slot._state().liveMs;
  at = [2, 1];                                            // back to the west room
  poll(); await settle(6);
  const rising = me();
  for (let i = 0; i < 120 && (me().walking || me().mode !== "stand"); i++) await later(100, 3);
  const back = me();
  check("walk: into the next room through its door; two reads by a sofa and they sit; placed off, they get up and go",
    going && going.walking && going.way.length === 2 && Math.abs(going.way[0][0] - 4.6) < 0.05 && Math.abs(going.way[1][0] - 5.4) < 0.05
    && there && !there.walking && there.at[0] === 8 && seated.mode === "seated" && seated.seat && seated.sitK === 1 && liveSeated === 0
    && Math.abs(seated.yaw) < 1e-6 && rising.mode === "rising" && back.mode === "stand" && back.at[0] === 2 && !back.walking,
    { going, there, seated, rising, back, liveSeated });
});
await tryCase("still: updates between reads count for nothing; a seat through a wall is never taken", async () => {
  at = [8, 2.3]; held = null;
  poll(); await settle(6);
  for (let i = 0; i < 40 && me().walking; i++) await later(100, 3);
  held = snap();                                          // the same read, handed over five times
  for (let i = 0; i < 5; i++) { poll(); await settle(4); }
  const same = me();
  held = null;
  // West of the wall, 1 m from the sofa's seat on the other side of it: no seat for them.
  at = [4.6, 1.4];
  poll(); await settle(6);
  for (let i = 0; i < 80 && me().walking; i++) await later(100, 3);
  poll(); await settle(6); poll(); await settle(6); poll(); await settle(6);
  for (let i = 0; i < 20; i++) await later(100, 3);
  const west = me();
  check("still: updates between reads count for nothing; a seat through a wall is never taken",
    same.stillReads <= 1 && same.mode === "stand" && !same.seat && west.mode === "stand" && !west.seat && west.noSeat === true,
    { same, west });
});
await tryCase("still: the sofa taken away, or the figure made simple, and they are on their feet", async () => {
  held = null; at = [8, 2.3];
  poll(); await settle(6);
  for (let i = 0; i < 80 && me().walking; i++) await later(100, 3);
  poll(); await settle(6); poll(); await settle(6);
  for (let i = 0; i < 40 && me().mode !== "seated"; i++) await later(100, 3);
  const sat = me();
  const sofa = FILE.pieces.fur_0000000b;
  delete FILE.pieces.fur_0000000b;                        // the sofa deleted
  slot.detach(); poll(); await settle(10);
  for (let i = 0; i < 60 && (me().mode !== "stand" || me().walking); i++) await later(100, 3);   // up, and back to their spot
  const up = me(), live = slot._state().liveMs;
  FILE.pieces.fur_0000000b = sofa;
  slot.detach(); poll(); await settle(10); poll(); await settle(6); poll(); await settle(6);
  for (let i = 0; i < 40 && me().mode !== "seated"; i++) await later(100, 3);
  const again = me();
  FILE.figures["person.alex"] = { params: { style: "simple", height_m: 1.75 }, origin: "build" };
  slot.detach(); poll(); await settle(10);
  const simple0 = me();
  for (let i = 0; i < 60 && me().walking; i++) await later(100, 3);
  const simple = me(), live2 = slot._state().liveMs;
  check("still: the sofa taken away, or the figure made simple, and they are on their feet",
    sat.mode === "seated" && up.mode === "stand" && !up.seat && !up.walking && live === 0 && again.mode === "seated"
    && simple0.mode === "stand" && !simple0.seat && simple.mode === "stand" && !simple.walking && live2 === 0,
    { sat: sat.mode, up, live, again: again.mode, simple, live2 });
});
LA.releaseLiveAboardSlot("gfx4");
await settle();

// ── floor ───────────────────────────────────────────────────────────────────
await tryCase("floor: a room's own floor colour is read, kept and only a #rrggbb", async () => {
  const f = FIN.readFinish({ rooms: { Den: { floor: "tile", floor_colour: "#AABBCC" }, Hall: { floor_colour: "red" } } });
  check("floor: a room's own floor colour is read, kept and only a #rrggbb",
    FIN.floorColourOf(f, "Den") === "#aabbcc" && FIN.floorColourOf(f, "Hall") === null && FIN.floorOf(f, "Den") === "tile"
    && FIN.finishSignature({ rooms: { Den: { floor_colour: "#112233" } } }).includes("#112233"), f);
});

console.log(JSON.stringify({ cases, failures }));
