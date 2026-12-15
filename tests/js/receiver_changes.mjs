// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Receivers that came, went, or were switched off, run for real under the DOM shim:
//   rule   views/aged_points.js agedPoints: which calibration points were taken when other receivers were in use
//   list   Calibration -> Model's points list marks them and counts them, and nothing else changes
//   off    views/switched_off.js switchedOff: who is reminded of, and from when
//   lines  its line on the Receivers page, and what each button sends
//
// usage: receiver_changes.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: bool}, failures: [...] }

import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
install(globalThis);
const view = (f) => import(pathToFileURL(join(WWW, "views", f)).href);
const { agedPoints } = await view("aged_points.js");
const OFF = await view("switched_off.js");
const CAL = await view("calibration.js");
const RX = await view("receivers.js");

const cases = {}, failures = [];
const check = (name, ok, info) => { cases[name] = !!ok; if (!ok) failures.push({ name, info: info === undefined ? null : info }); };

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const quiet = () => new Proxy(() => document.createElement("span"), { get: (_t, k) => k === "then" ? undefined : k === Symbol.toPrimitive ? () => "" : quiet() });
const text = (n) => (n && n.textContent) || "";

// ── rule ──
const P = (id, day, heard, extra = {}) => ({ id, collected_at: `${day}T12:00:00+00:00`, label: id, room: "Den", floor_id: "main", map_id: "m1",
  x_frac: 0.5, y_frac: 0.5, scanner_readings: heard.map(source => ({ source, mean_rssi: -60 })), ...extra });
const R = (...names) => names.map(source => ({ source, name: source }));
const aged = (points, radios) => { const r = agedPoints(points, radios); return r && points.filter(p => r.marks.get(p.id) && r.marks.get(p.id).aged).map(p => p.id).join(","); };
const eight = ["a", "b", "c", "d", "e", "f", "g", "h"];

check("the same receivers all along: none", aged([P("p1", "2026-03-01", ["a"]), P("p2", "2026-03-03", eight), P("p3", "2026-10-01", eight)], R(...eight)) === "");
check("a fresh calibration over a few days, few receivers near each point: none",
  aged([P("p1", "2026-03-01", ["a"]), P("p2", "2026-03-04", ["b", "c", "d"]), P("p3", "2026-03-07", ["e", "f", "g", "h"])], R(...eight)) === "");
check("two of eight came later: the points from before are aged, the later ones not",
  aged([P("old", "2026-03-01", eight.slice(0, 6)), P("new", "2026-10-01", eight)], R(...eight)) === "old");
check("one of eight came later: too little to say", aged([P("old", "2026-03-01", eight.slice(0, 7)), P("new", "2026-10-01", eight)], R(...eight)) === "");
check("one new receiver in a house of three is one receiver, not other receivers",
  aged([P("old", "2026-03-01", ["a", "b"]), P("new", "2026-10-01", ["a", "b", "c"])], R("a", "b", "c")) === "");
check("two of eight are gone: aged while they were there, not after",
  aged([P("old", "2026-03-01", eight), P("new", "2026-10-01", eight.slice(0, 6))], R(...eight.slice(0, 6))) === "old");
check("half of what the point heard itself is gone: aged",
  aged([P("x", "2026-10-01", ["a", "gone"]), P("y", "2026-10-01", eight)], R(...eight)) === "x");
check("a receiver no point ever heard says nothing", aged([P("p", "2026-10-01", ["a", "b"])], R("a", "b", "shed1", "shed2")) === "");
check("no receivers reporting, or no points: no answer", agedPoints([P("p", "2026-10-01", ["a"])], []) === null && agedPoints([], R("a")) === null && agedPoints(null, undefined) === null);
{
  const got = agedPoints([P("old", "2026-03-01", ["a", "b", "gone"]), P("undated", "2026-03-01", ["gone"], { collected_at: "" }),
    P("auto", "2026-03-01", ["a", "c", "d"], { label: "[auto] Keys" }), P("new", "2026-10-01", eight)], R(...eight));
  const m = got.marks.get("old");
  check("the counts of one point: heard it, still here, never heard it", m.heard === 3 && m.still === 2 && m.never === 6, m);
  check("a point with no date is said, not judged", got.undated === 1 && got.marks.get("undated").undated && !got.marks.get("undated").aged, got);
  check("a beacon's automatic points are not judged or counted", got.auto === 1 && got.total === 3 && !got.marks.has("auto"), got);
}

// ── list ──
const DAY = 86400000, now = Date.now();
function house(points, over = {}) {
  return { view: "calibration", dataMode: "live", _dataModeKnown: true, _modelLoaded: true, _calib: undefined, maps: { list: [] }, model: {},
    live: { snapshot: { source: "live", ble: { radios: R(...eight), advertisements: [] }, objects: { list: [] } } },
    settings: {}, calibration: { points, model: {} }, ...over };
}
function screen(state, { admin = true } = {}) {
  const sent = [], toasts = [];
  const actions = { renderRooms: () => {}, callWS: async () => ({}), wsCall: async () => ({}), settingsSet: async (p) => { sent.push(p); return {}; } };
  const ctx = { state, hass: { user: { is_admin: admin }, states: {} }, toast: (m, bad) => toasts.push([m, !!bad]),
    helpers: new Proxy({ el, helpBtn: () => el("button", {}, "?"), radioShortId: (s) => String(s || ""), mapImageUrl: () => "", errorText: (e) => String(e),
      scannerStatus: () => ({ label: "ok" }), esc: (s) => String(s) }, { get: (t, k) => k in t ? t[k] : quiet() }),
    actions: new Proxy(actions, { get: (t, k) => k in t ? t[k] : quiet() }) };
  return { ctx, sent, toasts };
}
function modelTab(points, over) {
  const st = house(points, over);
  const s = screen(st);
  CAL.render(s.ctx);
  st._calib.tab = "model";
  return CAL.render(s.ctx);
}
{
  const before = [P("old", "2026-03-01", eight.slice(0, 5)), P("new", "2026-10-01", eight), P("auto", "2026-10-01", eight, { label: "[auto] Keys" })];
  const copy = JSON.stringify(before);
  const root = modelTab(before);
  const marks = root.querySelectorAll('[data-aged-points="mark"]');
  check("list: each aged point is marked, with its counts", marks.length === 1 && text(marks[0]) === "taken with other receivers"
    && marks[0].getAttribute("title") === "Receivers that heard this point: 5. Still in the house: 5. Today's receivers that never heard it: 3.", marks.map(m => m.getAttribute("title")));
  const line = text(root.querySelector('[data-aged-points="line"]'));
  check("list: one line counts them", line === "1 of 2 points were taken when other receivers were in use. The points PadSpan takes by itself at pinned beacons are not counted.", line);
  check("list: no point is changed or moved", JSON.stringify(before) === copy);
  const none = modelTab([P("p", "2026-10-01", eight)]);
  check("list: nothing aged, nothing said", !none.querySelector("[data-aged-points]"));
  const sample = modelTab(before, { dataMode: "sample" });
  check("list: nothing in sample mode", !sample.querySelector("[data-aged-points]"));
  const undated = modelTab([P("p", "2026-10-01", eight, { collected_at: "" })]);
  check("list: points with no date are said so", text(undated.querySelector('[data-aged-points="line"]')) === "1 point holds no date, so PadSpan can't tell which receivers were in use then.",
    text(undated.querySelector('[data-aged-points="line"]')));
}

// ── off ──
const S = (over = {}, radio = {}, others = []) => ({ dataMode: "live", view: "receivers",
  settings: { excluded_scanners: ["g"], excluded_since: { g: { since: (now - 4 * DAY) / 1000, ...over } } },
  live: { snapshot: { ble: { radios: [{ source: "g", name: "garage-proxy", display_name: "Garage proxy", area_name: "Garage", last_heard_s: 3, ...radio }, ...others], advertisements: [] } } } });
const off = (s) => OFF.switchedOff(s, now);
check("off: four days off and heard: reminded, by its room", off(S()).length === 1 && off(S())[0].name === "Garage receiver", off(S()));
check("off: two in the room: by its own name", off(S({}, {}, [{ source: "g2", area_name: "Garage" }]))[0].name === "Garage proxy");
check("off: two days off: not yet", off(S({ since: (now - 2 * DAY) / 1000 })).length === 0);
check("off: not heard for over 10 minutes: nothing", off(S({}, { last_heard_s: 601 })).length === 0);
check("off: never heard: nothing", off(S({}, { last_heard_s: null })).length === 0);
check("off: gone from the house: nothing", (() => { const s = S(); s.live.snapshot.ble.radios = []; return off(s).length === 0; })());
check("off: Keep it off: nothing", off(S({ keep_off: true })).length === 0);
check("off: back on: nothing", (() => { const s = S(); s.settings.excluded_scanners = []; return off(s).length === 0; })());
check("off: marked disabled too: nothing (turning it back on here would not)", off(S({}, { disabled: true })).length === 0);
check("off: sample mode and before the first snapshot: nothing", off({ ...S(), dataMode: "sample" }).length === 0 && off({ ...S(), live: null }).length === 0);

// ── lines ──
{
  const day = new Date(now - 4 * DAY);
  const words = day.toLocaleDateString("en", { month: "short", day: "numeric", ...(day.getFullYear() === new Date(now).getFullYear() ? {} : { year: "numeric" }) });
  const st = S({}, {}, [{ source: "k", name: "Kitchen proxy", last_heard_s: 2 }]);
  st.settings.excluded_scanners = ["g", "z"];
  const s = screen(st);
  const root = RX.render(s.ctx);
  const line = root.querySelector('[data-switched-off="g"]');
  check("lines: on its row in Receivers, with the local day", text(line).startsWith(`Garage receiver has been switched off in PadSpan since ${words} and is still working.`), text(line));
  check("lines: only on its own row", root.querySelectorAll('[data-switched-off="lines"]').length === 1);
  check("lines: drawing it changes nothing", s.sent.length === 0, s.sent);
  line.querySelector('[data-switched-off="on"]').click(); await flush();
  check("lines: Turn it back on takes only that one off the list", JSON.stringify(s.sent) === '[{"excluded_scanners":["z"]}]', s.sent);
  s.sent.length = 0;
  line.querySelector('[data-switched-off="keep"]').click(); await flush();
  check("lines: Keep it off", JSON.stringify(s.sent) === '[{"excluded_keep_off":"g"}]', s.sent);
  check("lines: since at least", text(OFF.switchedOffLines(screen(S({ at_least: true })).ctx)).includes(`since at least ${words} and is still working`));
  check("lines: an administrator's only", OFF.switchedOffLines(screen(S(), { admin: false }).ctx) === null);
  check("lines: not on a wall screen", OFF.switchedOffLines(screen({ ...S(), kioskMode: true }).ctx) === null);
  const plain = S(); plain.settings = {};
  check("lines: nothing switched off, nothing drawn", OFF.switchedOffLines(screen(plain).ctx) === null && !RX.render(screen(plain).ctx).querySelector("[data-switched-off]"));
}

// ── the Overview and Bluetooth -> Scanners ──
{
  const OV = await view("overview.js"), BT = await view("bluetooth.js");
  for (const complexity of ["advanced", "basic"]) {
    for (const [what, over, n] of [["said", {}, 1], ["kept off", { keep_off: true }, 0]]) {
      const st = { ...S(over), view: "overview", complexity, _dataModeKnown: true, _modelLoaded: true, timing: {}, maps: { list: [] }, roomTagMap: {},
        calibration: { points: [] }, model: { room_geometry_m: {}, floors: [{ id: "main", name: "Main", level: 0 }] } };
      Object.assign(st.live.snapshot, { objects: { list: [], summary: { total: 0 } }, rooms: [], tags: [] });
      const got = OV.renderClassic(screen(st).ctx).querySelectorAll('[data-switched-off="g"]').length;
      check(`overview: ${complexity}: ${what}`, got === n, got);
    }
  }
  const st = { ...S(), view: "bluetooth", btTab: "scanners", complexity: "advanced", _dataModeKnown: true, maps: { list: [] }, calibration: { points: [] }, model: {} };
  Object.assign(st.live.snapshot, { objects: { list: [] } });
  const got = BT.render(screen(st).ctx).querySelectorAll('[data-switched-off="g"]').length;
  check("bluetooth: on its row in Scanners", got === 1, got);
}

process.stdout.write(JSON.stringify({ cases, failures }) + "\n", () => process.exit(0));
