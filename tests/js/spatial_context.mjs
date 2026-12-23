// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Read it from Spatial Context (views/rough_plan.js readSpatialContext, #108) RUN under the DOM shim with panel.js's own
// el(), against Spatial Context's own answers (its websocket_api.py: list_floors with has_layout, get_layout an empty
// skeleton for a floor never traced) and the plan file's command (padspan_ha/maps_scan_create):
//
//   handoff   the floors asked for (not one Spatial Context says has no layout; an older one that doesn't say, each),
//             only the traced ones sent, with only what a plan is drawn from, down the plan file's own command for the
//             floor chosen; the document sent is printed for tests/test_plan_file_import.py to read with parse_plan_file
//   untraced  an older Spatial Context with nothing traced: "no floor traced yet", nothing sent
//   failed    Spatial Context not answering: "couldn't be read", nothing sent
//   words     the server's refusals and the doors' scale in Spatial Context's words, never a file's ("type its width",
//             "save only the floor plan"); the button says what it reads while it reads
//
// usage: spatial_context.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: ok}, failures: [...], sent: <the document handed off> }

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import * as shim from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: spatial_context.mjs <www/padspan-ha dir>"); process.exit(2); }
shim.install(globalThis);
Object.defineProperty(globalThis.Node.prototype, "options", { get() { return (this.children || []).filter(c => c.tagName === "OPTION"); }, set() {}, configurable: true });

const src = readFileSync(join(WWW, "panel.js"), "utf-8").replace(/\r\n/g, "\n");
const elStart = src.indexOf("function el(tag, attrs={}, children=[]){");
const el = new Function("return " + src.slice(elStart, src.indexOf("\n}\n", elStart) + 2).replace(/^function el/, "function"))();
const ROUGH = await import(pathToFileURL(join(WWW, "views", "rough_plan.js")).href);

const failures = [], cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, String(e && e.stack || e).slice(0, 1500)); } };
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 10; i++) await tick(); };
const quiet = () => new Proxy(() => document.createElement("span"), {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive || k === "toString" ? () => "" : quiet()),
  apply: () => document.createElement("span"),
});

// A floor as Spatial Context keeps it (tests/test_plan_file_import.py _sc_layout): 100 units are 5 m by its Set scale;
// with what a layout holds beyond a plan (its background, its view), which is never sent.
const LAYOUT = {
  background_image_id: "img_1", background_opacity: 0.5, view_box: [0, 0, 400, 300], building_id: "b1",
  rooms: [{ id: "r1", name: "Cooking", area_id: "kitchen", points: [[0, 0], [100, 0], [100, 100], [0, 100]] },
          { id: "r2", name: "Den", area_id: null, points: [[100, 0], [200, 0], [200, 100], [100, 100]] }],
  walls: [{ id: "outer", material: "brick_veneer", thickness_cm: 11, points: [[0, 0], [200, 0], [200, 100], [0, 100], [0, 0]] },
          { id: "inner", material: "timber_frame", points: [[100, 0], [100, 100]] }],
  openings: [{ id: "d1", wallId: "inner", type: "door", x: 100, y: 50, width: 17 }, { id: "w1", wallId: "outer", type: "window", x: 50, y: 0, width: 30 }],
  pins: [{ id: "p1", device_id: "dev_lamp", x: 50, y: 50, room_id: "r1", height_m: null }],
  scale: { points: [[0, 0], [100, 0]], meters: 5.0 },
};
const EMPTY = { background_image_id: null, rooms: [], walls: [], openings: [], pins: [], scale: null };   // storage._empty_floor

function page(server) {
  const calls = [], toasts = [], made = [], events = [];
  const state = { complexity: "advanced", dataMode: "live", view: "maps", settings: { units_feet: false },
    model: { floors: [{ id: "main", name: "Ground" }, { id: "upstairs", name: "Top" }] },
    _roughPlan: { open: true, kind: "file", across: "", down: "", busy: false, msg: "", walk: null, apple: [] } };
  const ctx = {
    state, hass: { user: { is_admin: true }, states: {}, config: { components: ["zha", "spatial_context"] } }, toast: (m) => toasts.push(m),
    helpers: new Proxy({ el, esc: (s) => String(s ?? ""), helpBtn: () => el("button", {}, "?") }, { get: (tg, k) => (k in tg ? tg[k] : quiet()) }),
    actions: new Proxy({
      callWS: (p) => { calls.push(p); const f = server[p.type]; return f ? Promise.resolve().then(() => f(p)) : Promise.resolve({}); },
      renderRooms: () => {}, telemetryEvent: (e) => events.push(e),
    }, { get: (tg, k) => (k in tg ? tg[k] : quiet()) }),
  };
  const opts = { floors: [["main", "Ground"], ["upstairs", "Top"]], floorId: () => "main", onMade: async (m) => { made.push(m); },
    toBase64: async (b) => Buffer.from(await b.arrayBuffer()).toString("base64") };
  const button = () => ROUGH.render(ctx, opts).querySelector('[data-rough="spatial-context"]');
  return { ctx, opts, calls, toasts, made, events, button, msg: () => state._roughPlan.msg,
    sent: (type) => calls.filter(c => c.type === type) };
}
const MADE = { ok: true, map: { id: "m_sc" }, rooms: 2, walls: 5, file: "spatial_context", scale: "file", skipped: [{ what: "devices", n: 1 }] };
let handed = null;

await tryCase("handoff", async () => {
  const p = page({
    "spatial_context/list_floors": () => ({ floors: [
      { floor_id: "main", name: "Ground Floor" },                       // an older Spatial Context: no has_layout
      { floor_id: "upstairs", name: "Top Floor", has_layout: false },    // nothing saved there: never asked
      { floor_id: "garage", name: "Garage", has_layout: true }] }),       // saved, then cleared: asked, nothing traced
    "spatial_context/get_layout": (q) => (q.floor_id === "main" ? LAYOUT : EMPTY),
    "padspan_ha/maps_scan_create": () => MADE,
  });
  const b = p.button();
  check("handoff", !!b && b.textContent === "Read it from Spatial Context", b && b.textContent);
  b.click(); await settle();
  const asked = p.sent("spatial_context/get_layout").map(c => c.floor_id);
  const create = p.sent("padspan_ha/maps_scan_create");
  check("handoff", JSON.stringify(asked) === JSON.stringify(["main", "garage"]), asked);
  check("handoff", create.length === 1 && create[0].floor_id === "main" && create[0].name === "", create.map(c => ({ ...c, file_base64: "…" })));
  // Read only: nothing but Spatial Context's two reads and the plan file's own command.
  check("handoff", p.calls.every(c => ["spatial_context/list_floors", "spatial_context/get_layout", "padspan_ha/maps_scan_create"].includes(c.type)), p.calls.map(c => c.type));
  const doc = create.length ? JSON.parse(Buffer.from(create[0].file_base64, "base64").toString("utf-8")) : null;
  handed = doc;
  check("handoff", doc && doc.format === ROUGH.SC_FORMAT && doc.version === 1 && doc.floors.length === 1 && doc.floors[0].floor_id === "main"
    && doc.floors[0].name === "Ground Floor", doc && doc.floors.map(f => f.floor_id));
  check("handoff", doc && JSON.stringify(Object.keys(doc.floors[0].layout).sort()) === JSON.stringify(["openings", "pins", "rooms", "scale", "walls"]),
    doc && Object.keys(doc.floors[0].layout));
  check("handoff", p.made.length === 1 && p.toasts.length === 1 && p.toasts[0].startsWith("Plan read: 2 room outlines, drawn to scale.")
    && p.events.includes("rough_plan:file_sc") && p.events.includes("rough_plan:file_spatial_context"), { toasts: p.toasts, events: p.events });
});

await tryCase("untraced", async () => {
  const p = page({ "spatial_context/list_floors": () => ({ floors: [{ floor_id: "main", name: "Ground Floor" }, { floor_id: "upstairs", name: "Top Floor" }] }),
    "spatial_context/get_layout": () => EMPTY });
  p.button().click(); await settle();
  check("untraced", p.msg() === "Spatial Context has no floor traced yet. Trace one there first." && p.sent("spatial_context/get_layout").length === 2
    && !p.sent("padspan_ha/maps_scan_create").length && p.events.includes("rough_plan:file_sc_failed"), { msg: p.msg(), calls: p.calls.map(c => c.type) });
});

await tryCase("failed", async () => {
  const p = page({ "spatial_context/list_floors": () => { throw new Error("unknown_command"); } });
  p.button().click(); await settle();
  check("failed", p.msg() === "Spatial Context couldn't be read. Check it is set up in Home Assistant, and try again." && !p.sent("padspan_ha/maps_scan_create").length, p.msg());
});

await tryCase("words", async () => {
  const one = { "spatial_context/list_floors": () => ({ floors: [{ floor_id: "main", name: "Ground Floor", has_layout: true }] }),
    "spatial_context/get_layout": () => LAYOUT };
  // Larger than a floor of a house at its own scale: its Set scale is what to check, not a unit or a width typed.
  const big = page({ ...one, "padspan_ha/maps_scan_create": () => ({ ok: false, code: "too_large",
    message: "This scan is larger than a floor of a house (200 m at most, 3,000 walls), so it wasn't drawn." }) });
  big.button().click(); await settle();
  check("words", big.msg() === "This floor is larger than a floor of a house (200 m at most) at its scale in Spatial Context, so it wasn't drawn. Check Set scale on it there.", big.msg());
  const said = [big.msg()];
  // Too many walls or wall points (review C2): counted, not measured, so its own words, never "Check Set scale".
  const many = page({ ...one, "padspan_ha/maps_scan_create": () => ({ ok: false, code: "too_large", why: "sc_too_many",
    message: "This floor in Spatial Context has more walls than a floor of a house (3,000 at most), or its doors and windows sit on walls traced with too many points, so it wasn't drawn. Trace its walls there with fewer points." }) });
  many.button().click(); await settle();
  check("words", many.msg().startsWith("This floor in Spatial Context has more walls than a floor of a house (3,000 at most)")
    && many.msg().endsWith("Trace its walls there with fewer points.") && !/scale/i.test(many.msg()), many.msg());
  said.push(many.msg());
  // Nothing the server could draw: as Spatial Context's.
  const empty = page({ ...one, "padspan_ha/maps_scan_create": () => ({ ok: false, code: "empty", message: "Nothing to draw: no walls or rooms were found in this file." }) });
  empty.button().click(); await settle();
  check("words", empty.msg() === "Spatial Context has no floor traced yet. Trace one there first.", empty.msg());
  said.push(empty.msg());
  // Its scale from its doors: Spatial Context's Set scale named, never "the file has no unit".
  const doors = page({ ...one, "padspan_ha/maps_scan_create": () => ({ ...MADE, scale: "doors" }) });
  doors.button().click(); await settle();
  check("words", doors.toasts.length === 1 && doors.toasts[0].includes("This floor has no scale in Spatial Context, so its scale was taken from its doors")
    && !doors.toasts[0].includes("The file has no unit"), doors.toasts);
  said.push(...doors.toasts);
  check("words", said.every(w => !/type its width|Save only the floor plan|this file/i.test(w)), said);
  // While it reads: the button says Spatial Context is being read.
  let release;
  const slow = page({ ...one, "spatial_context/get_layout": () => new Promise(r => { release = () => r(LAYOUT); }),
    "padspan_ha/maps_scan_create": () => MADE });
  slow.button().click(); await settle();
  const busy = slow.button();
  check("words", busy.textContent === "Reading Spatial Context…" && busy.disabled === true, busy.textContent);
  release(); await settle();
  check("words", slow.made.length === 1 && slow.ctx.state._roughPlan.busy === false, slow.made.length);     // read, and the way closed
});

process.stdout.write(JSON.stringify({ cases, failures, sent: handed }) + "\n", () => process.exit(0));
