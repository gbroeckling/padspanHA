// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Ripple's radio links (#108, the link overlay) RUN under the DOM shim:
//
//   draw      views/ripple_links.js's underlay through iso_lights.js buildIsoSVG for real: a link with an end only near
//             (its switch not placed) is one dashed line between its two ends, on its own floor only, with a dot at
//             each end; a link both of whose switches are placed is a plain line; nothing handed, nothing drawn
//   settings  Settings → Ripple's list of links (views/settings.js _rippleLinksList) against padspan_ha/ripple_links's
//             answer: how many can be drawn, each link's rooms in order, and why one can't be (a switch on no map, two
//             floors, both ends in one room)
//   why       the ⋯ list's line while no link can be drawn (whyNone), by the links' own whys: placing a switch only
//             where that mends it, never for links whose switches are on two floors
//
// usage: ripple_links.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: ok}, failures: [...] }

import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: ripple_links.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const failures = [], cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, String(e && e.stack || e).slice(0, 1500)); } };
const tick = () => new Promise(r => (globalThis._realSetTimeout || setTimeout)(r, 0));
const url = (...p) => pathToFileURL(join(WWW, ...p)).href;
const RL = await import(url("views", "ripple_links.js"));
const ISO = await import(url("views", "iso_lights.js"));
const S = await import(url("views", "settings.js"));

const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }],
  areas: [], light_positions_m: {}, rf_barriers_m: [],
  room_geometry_m: { Kitchen: rect("main", 0, 0, 4, 4), Hall: rect("main", 4.1, 0, 6, 4), "Living Room": rect("main", 6.1, 0, 10, 4),
                     Bedroom: rect("upper", 0, 0, 4, 4) },
};
// padspan_ha/ripple_links's answer, as ripple.link_map makes it.
const end = (name, how, x, y, room, floor_id = "main") => ({ name, how, x_m: x, y_m: y, floor_id, room });
const ANSWER = {
  links: [
    { entities: ["binary_sensor.kitchen_from_living", "binary_sensor.living_from_kitchen"], drawn: true, why: null, floor_id: "main",
      a: end("Kitchen switch", "placed", 1, 2, "Kitchen"), b: end("Living room switch", "room", 8.05, 2, "Living Room"), rooms: ["Kitchen", "Hall", "Living Room"] },
    { entities: ["binary_sensor.hall_from_kitchen"], drawn: true, why: null, floor_id: "main",
      a: end("Kitchen switch", "placed", 1, 2, "Kitchen"), b: end("Hall switch", "placed", 5, 1, "Hall"), rooms: ["Kitchen", "Hall"] },
    { entities: ["binary_sensor.living_from_den"], drawn: false, why: "unplaced", floor_id: null, rooms: [],
      a: end("Den switch", "none", null, null, null, null), b: end("Living room switch", "room", 8.05, 2, "Living Room") },
    { entities: ["binary_sensor.kitchen_from_bedroom"], drawn: false, why: "floors", floor_id: null, rooms: [],
      a: end("Bedroom switch", "placed", 2, 2, "Bedroom", "upper"), b: end("Kitchen switch", "placed", 1, 2, "Kitchen") },
    { entities: ["binary_sensor.pantry_from_larder"], drawn: false, why: "together", floor_id: "main", rooms: ["Kitchen"],
      a: end("Larder switch", "room", 2, 2, "Kitchen"), b: end("Pantry switch", "room", 2, 2, "Kitchen") },
  ],
  counts: { pairs: 5, drawn: 2, near: 1, unplaced: 1, floors: 1, together: 1 },
};
const STATES = { "binary_sensor.living_from_kitchen": { state: "off" }, "binary_sensor.kitchen_from_living": { state: "off" },
                 "binary_sensor.hall_from_kitchen": { state: "on" } };

await tryCase("draw", async () => {
  const draw = (underlay) => ISO.buildIsoSVG(MODEL, {}, new Set(), null, 150, 0, {}, false, MODEL.floors, { codeChip: true, ...(underlay ? { underlay } : {}) });
  const plain = draw(null);
  const u = RL.underlayOf(ANSWER, STATES);
  const svg = draw(u);
  const lines = [...svg.matchAll(/<polyline points="([^"]+)" fill="none" stroke="([^"]+)" stroke-width="([\d.]+)" stroke-linecap="round"( stroke-dasharray="[^"]+")? opacity="([\d.]+)" pointer-events="none"\/>/g)]
    .map(m => ({ pts: m[1].split(" ").map(p => p.split(",").map(Number)), color: m[2], width: Number(m[3]), dash: (m[4] || "").replace(/^ stroke-dasharray="|"$/g, "") }));
  // The two links drawn, one line each; the near one dashed (its living-room end isn't placed), the placed one plain.
  check("draw", lines.length === 2, lines);
  const near = lines.find(l => l.dash), placed = lines.find(l => !l.dash);
  check("draw", near && near.dash === "7,5" && near.color === RL.LOOK.off.color && near.pts.length === 2, near);
  check("draw", placed && placed.color === RL.LOOK.on.color && placed.width === RL.LOOK.on.width, placed);
  // Its two ends are where the floor's own points are drawn: the line from the kitchen switch's point to the living
  // room's, left to right across the floor as the rooms are.
  const kitchen = svg.match(/data-room="Kitchen"[^>]*>[\s\S]*?<text x="([\d.]+)"/), living = svg.match(/data-room="Living Room"[^>]*>[\s\S]*?<text x="([\d.]+)"/);
  check("draw", near && kitchen && living && near.pts[0][0] < near.pts[1][0] && Number(kitchen[1]) < Number(living[1]), { near, kitchen: kitchen && kitchen[1], living: living && living[1] });
  // A dot at each end of the two drawn links (a ring where the end isn't placed), nothing for the three not drawn.
  const dots = (svg.match(/<polygon points="[^"]+" fill="[^"]+" fill-opacity="[\d.]+" stroke="[^"]+" stroke-width="1" stroke-linejoin="round" opacity="[\d.]+" pointer-events="none"\/>/g) || []).length;
  check("draw", dots === 4 && u.length === 6, { dots, u: u.length });
  // Nothing handed, or nothing to draw: the drawing is the one without links.
  check("draw", draw([]) === plain && draw(RL.underlayOf({ links: ANSWER.links.filter(l => !l.drawn) }, STATES)) === plain && !plain.includes("<polyline"), "a link changed a plain map");
});

await tryCase("settings", async () => {
  const el = (tag, attrs = {}, kids = []) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== undefined && v !== null) n.setAttribute(k, String(v));
    for (const c of Array.isArray(kids) ? kids : [kids]) if (c !== null && c !== undefined) n.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    return n;
  };
  const asked = [];
  const ctx = { actions: { wsCall: async (type, data) => { asked.push([type, data]); return ANSWER; } } };
  const box = S._rippleLinksList(ctx, el);
  await tick(); await tick(); await tick();
  const items = box.querySelectorAll("li").map(n => n.textContent);
  check("settings", JSON.stringify(asked) === JSON.stringify([["padspan_ha/ripple_links", {}]]), asked);
  check("settings", box.textContent.includes("2 of 5 links can be drawn on the Atlas"), box.textContent.slice(0, 200));
  check("settings", JSON.stringify(items) === JSON.stringify([
    "Kitchen switch ↔ Living room switch: Kitchen → Hall → Living Room",
    "Kitchen switch ↔ Hall switch: Kitchen → Hall",
    "Den switch ↔ Living room switch: not drawn: Den switch isn't on the map. Place it on the Atlas, or put it in a Home Assistant area drawn as a room.",
    "Bedroom switch ↔ Kitchen switch: not drawn: its two switches are on different floors",
    "Larder switch ↔ Pantry switch: not drawn: both ends in Kitchen. Place its switches on the Atlas to draw the line.",
  ]), items);
  // No links yet: Ripple's firmware said; the call failing: said, never an empty list.
  const none = S._rippleLinksList({ actions: { wsCall: async () => ({ links: [], counts: {} }) } }, el);
  const down = S._rippleLinksList({ actions: { wsCall: async () => { throw new Error("down"); } } }, el);
  await tick(); await tick(); await tick();
  check("settings", none.textContent.includes("firmware 5.0.5") && down.textContent.includes("couldn't be read just now"), [none.textContent, down.textContent]);
});

await tryCase("why", async () => {
  const only = (...whys) => ({ links: ANSWER.links.filter(l => whys.includes(l.why)) });
  const unplaced = RL.whyNone(only("unplaced")), floors = RL.whyNone(only("floors")), together = RL.whyNone(only("together"));
  // A link drawn: nothing to say. Nothing known yet: nothing. No links: Ripple's firmware.
  check("why", RL.whyNone(ANSWER) === "" && RL.whyNone(null) === "" && RL.whyNone({ links: [] }).includes("firmware 5.0.5"), RL.whyNone(ANSWER));
  check("why", /place the switches at both ends of a link on the map/.test(unplaced), unplaced);
  // Every link on two floors (review C5): that said, never "place the switches" (placing mends none of them).
  check("why", /different floors/.test(floors) && !/place/i.test(floors), floors);
  // Both ends in one room, neither placed: placing them is the mend, putting them in a room is not (they are in one).
  check("why", /in one room/.test(together) && /Place them on the Atlas/.test(together) && !/put them in a room/.test(together), together);
  // Several: the one placing a switch mends first.
  check("why", RL.whyNone(only("unplaced", "floors", "together")) === unplaced && RL.whyNone(only("floors", "together")) === together,
    [RL.whyNone(only("unplaced", "floors", "together")), RL.whyNone(only("floors", "together"))]);
});

process.stdout.write(JSON.stringify({ cases, failures }) + "\n", () => process.exit(0));
