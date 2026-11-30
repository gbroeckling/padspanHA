// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The robot vacuum in the 3D house (views/live_aboard_tracked.js vacuumOf,
// wantedOf): a snapshot with no `vacuum` key draws exactly what it drew
// before; with one, a "Robot vacuum" marker stands where its map says,
// whenever the snapshot is read (Show tags or Show people; 2026-11-24), and
// its small card says a hold opens its robovac card.
//
// usage: vacuum_marker.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";

const WWW = process.argv[2];
const TR = await import(pathToFileURL(join(WWW, "views", "live_aboard_tracked.js")).href);
const cases = {}, failures = [];
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail }); };

const snap = { objects: { list: [{ key: "AA", x_m: 1, y_m: 2, floor_id: "main", kind: "ble", user_label: "Keys", identified: true }] } };
const base = { model: {}, snapshot: snap, tags: true, people: false, states: {} };
const before = JSON.stringify(TR.wantedOf(base));
check("none:unchanged", JSON.stringify(TR.wantedOf({ ...base, snapshot: { ...snap } })) === before, before);
check("none:null", TR.vacuumOf(snap) === null && TR.vacuumOf(null) === null && TR.vacuumOf({ vacuum: { x_m: "x" } }) === null);
const withVac = TR.wantedOf({ ...base, snapshot: { ...snap, vacuum: { x_m: 3.5, y_m: 4.25, floor_id: "main", ts: Date.now() / 1000 } } });
const v = withVac.find(w => w.key === "vacuum");
check("vac:drawn", v && v.x === 3.5 && v.y === 4.25 && v.floor_id === "main" && v.name === "Robot vacuum", v);
check("vac:others-kept", JSON.stringify(withVac.filter(w => w.key !== "vacuum")) === before);
check("vac:card", v && v.card.title === "Robot vacuum" && v.card.lines.includes("Seen just now"), v && v.card);
// Show tags and Show people both off: the robot alone, from the robot's own read (the owner, 2026-11-24).
const off = TR.wantedOf({ ...base, tags: false, snapshot: { ...snap, vacuum: { x_m: 3.5, y_m: 4.25 } } });
check("vac:tags-off", off.length === 1 && off[0].key === "vacuum", off.map(w => w.key));
check("vac:no-snapshot", TR.wantedOf({ ...base, tags: false, snapshot: null }).length === 0);
const people = TR.wantedOf({ ...base, tags: false, people: true, snapshot: { ...snap, vacuum: { x_m: 3.5, y_m: 4.25 } } });
check("vac:people-on", people.some(w => w.key === "vacuum") && !people.some(w => w.key === "beacon:AA"));
check("vac:hold-said", v && v.card.lines.includes("Hold it for its card"), v && v.card);
// How far its clean has got (snapshot.vacuum.progress, robot_progress.py; the owner, 2026-11-29): a badge while the
// backend sends a number (only while it cleans or holds a clean paused), held to 0-99, a line on its card; none else.
const at = { x_m: 3.5, y_m: 4.25, floor_id: "main", ts: Date.now() / 1000 };
const vp = (progress) => TR.vacuumOf({ vacuum: { ...at, ...(progress === undefined ? {} : { progress }) } });
check("progress:none", vp().badge === null && vp().pct === null && vp().card.lines.length === 3 && vp().name === "Robot vacuum", vp());
const p42 = vp({ pct: 42, source: "robot" });
check("progress:badge", p42.badge === "42 %" && p42.pct === 42 && p42.name === "Robot vacuum"
  && p42.card.lines[1] === "42 % of this clean done" && p42.card.lines.includes("Hold it for its card"), p42);
check("progress:clamp", vp({ pct: 100 }).badge === "99 %" && vp({ pct: 140 }).badge === "99 %" && vp({ pct: -5 }).badge === "0 %"
  && vp({ pct: 41.6 }).badge === "42 %" && vp({ pct: 0 }).badge === "0 %", [vp({ pct: 100 }).badge, vp({ pct: -5 }).badge]);
check("progress:bad-hidden", [null, {}, { pct: "42" }, { pct: NaN }, { pct: Infinity }, "42"].every(p => vp(p).badge === null && vp(p).card.lines.length === 3));
check("progress:wanted", TR.wantedOf({ ...base, tags: false, snapshot: { ...snap, vacuum: { ...at, progress: { pct: 7 } } } })[0].badge === "7 %");
console.log(JSON.stringify({ cases, failures }));
