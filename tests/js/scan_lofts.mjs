// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Lofts a room scan shows (views/scan_lofts.js) RUN under the DOM shim with panel.js's own el(), through the real
// Mapping view (views/maps.js), against a fake server shaped as scan_lofts.py answers: a line on the row of a scan with
// lofts and nowhere else, nothing asked until it is pressed; the card draws each loft over the scan with its open edges
// (solid where a railing was seen, dashed where not), says its height to check with a tape, and waits for the scan to be
// lined up (Keep off, the plain line said); lined up, Keep sends the loft and the name typed, and the answer is said;
// a kept loft shows its Undo, which sends; Not a loft sends; no floor at its height is said with the floor above and a
// link to Home Assistant's floors; a refusal is said in words; feet where the panel shows feet; nothing for a
// non-admin, in Sample or on a wall screen.
//
// usage: scan_lofts.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: ok}, failures: [...] }

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import * as shim from "./dom_shim.mjs";

const WWW = process.argv[2];
shim.install(globalThis);
Object.defineProperty(globalThis.Node.prototype, "options", { get() { return (this.children || []).filter(c => c.tagName === "OPTION"); }, set() {}, configurable: true });

const src = readFileSync(join(WWW, "panel.js"), "utf-8").replace(/\r\n/g, "\n");
const elStart = src.indexOf("function el(tag, attrs={}, children=[]){");
const el = new Function("return " + src.slice(elStart, src.indexOf("\n}\n", elStart) + 2).replace(/^function el/, "function"))();
const MAPS = await import(pathToFileURL(join(WWW, "views", "maps.js")).href);

const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const quiet = () => new Proxy(() => document.createElement("span"), {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive || k === "toString" ? () => "" : quiet()),
  apply: () => document.createElement("span"),
});

// A made-up house: the plan n1 of the main floor, the scan s9 of an open-plan room with two lofts (scan_lofts.scan_record's
// record: fractions of its 1100 x 700 picture), and a scan s2 with none.
const N1 = { id: "n1", name: "Main plan", floor_id: "main", created: "2026-01-01", image: { width: 1000, height: 800 }, receivers: [], room_bounds: {} };
const LOFTS = [
  { n: 1, outline: [[0.0455, 0.0714], [0.3182, 0.0714], [0.3182, 0.9286], [0.0455, 0.9286]], floor_m: 2.75, over: "Kitchen", confidence: "medium",
    evidence: ["railing", "wall_heights"], area_m2: 18, state: "open", edges: [{ a: [0.3182, 0.0714], b: [0.3182, 0.9286], railing_seen: true }] },
  { n: 2, outline: [[0.7273, 0.0714], [0.9545, 0.0714], [0.9545, 0.5714], [0.7273, 0.5714]], floor_m: 2.75, over: "Living room", confidence: "high",
    evidence: ["raised_floor", "railing", "furniture"], area_m2: 8.8, state: "open",
    edges: [{ a: [0.7273, 0.5714], b: [0.7273, 0.0714], railing_seen: true }, { a: [0.9545, 0.5714], b: [0.7273, 0.5714], railing_seen: false }] }];
const S9 = { id: "s9", name: "Great room scan", floor_id: "main", kind: "scan", created: "2026-12-21", image: { width: 1100, height: 700 }, receivers: [], room_bounds: {},
  scan: { rooms: [], corners: [], placed: { fit: true }, lofts: LOFTS, rises: { to_m: 5.2, outline: [] } } };
const S2 = { id: "s2", name: "Den scan", floor_id: "main", kind: "scan", created: "2026-12-20", image: { width: 400, height: 300 }, receivers: [], room_bounds: {},
  scan: { rooms: [{ name: "Den", points: [[0, 0], [1, 0], [1, 1], [0, 1]] }], corners: [] } };
const TFS = { n1: { scale_x_m: 10, scale_y_m: 8 }, s9: { scale_x_m: 11, scale_y_m: 7, origin_x_m: 19.5, origin_y_m: -0.5 }, s2: { scale_x_m: 4, scale_y_m: 3 } };

function house(o = {}) {
  const calls = [], renders = { n: 0 }, h = { calls, renders, state: null, kept: {} };
  const state = {
    complexity: "advanced", mapsTab: "library", dataMode: o.dataMode || "live", view: "maps", kioskMode: !!o.kiosk,
    settings: { setup_progress: {}, units_feet: !!o.feet }, _mapsLoaded: true, _modelLoaded: true, calibration: { points: [] },
    maps: { list: JSON.parse(JSON.stringify(o.maps || [N1, S9, S2])) },
    model: { floors: [{ id: "main", floor_id: "main", name: "Main" }, { id: "upper", floor_id: "upper", name: "Upper" }], map_transforms: JSON.parse(JSON.stringify(TFS)), areas: [] },
  };
  h.state = state;
  const loftRow = (n) => {
    const k = h.kept[n];
    if (k === "kept") return { n, state: "kept", kept: { room: n === 1 ? "Kitchen loft" : "Nook", floor: "Upper", made: true, edges: 1, rises: ["Great room"] } };
    if (k === "not") return { n, state: "not_a_loft" };
    if (o.notLinedUp) return { n, state: "open", why: "not_lined_up" };
    if (o.noFloor) return { n, state: "open", why: "no_floor", above: { floor: "Upper", height_m: 3.2 } };
    return { n, state: "open", floor: "Upper", room: n === 1 ? "Kitchen loft" : "Living room loft", existing: false };
  };
  const server = {
    "padspan_ha/scan_lofts_preview": () => ({ ok: true, lined_up: !o.notLinedUp, lofts: [loftRow(1), loftRow(2)], rises: { to_m: 5.2, rooms: ["Great room"] } }),
    "padspan_ha/scan_lofts_keep": (p) => {
      if (o.keepRefused) return { ok: false, code: "name_taken", message: "There is already a room with that name. Pick another." };
      h.kept[p.loft] = "kept";
      return { ok: true, room: p.name || "Kitchen loft", floor: "Upper", made: true, edges: 1, rises: ["Great room"], rises_m: 5.2, backup_id: "bk_1" };
    },
    "padspan_ha/scan_lofts_not": (p) => { h.kept[p.loft] = "not"; return { ok: true }; },
    "padspan_ha/scan_lofts_undo": (p) => { delete h.kept[p.loft]; return { ok: true, put_back: 3, left_as_is: 0 }; },
    "padspan_ha/plan_carry_list": () => ({ plans: [] }),
  };
  const actions = {
    callWS: (p) => { calls.push(p); const f = server[p.type]; return f ? Promise.resolve(f(p)) : Promise.resolve({}); },
    renderRooms: () => { renders.n++; }, renderNav: () => {}, setMapsTab: (tab) => { state.mapsTab = tab; }, mapsSetActive: (id) => { state.activeMapId = id; },
    showView: (v) => { state.view = v; }, mapsRefresh: () => {}, modelRefresh: () => { h.refreshed = (h.refreshed || 0) + 1; }, telemetryEvent: () => {},
    calibrationGet: () => Promise.resolve({ points: [] }),
  };
  h.ctx = {
    state, hass: { user: { is_admin: o.admin !== false }, states: {} }, toast: () => {},
    helpers: new Proxy({ el, esc: (s) => String(s ?? ""), helpBtn: () => el("button", {}, "?"), mapImageUrl: () => "/x.png", pill: (x) => el("span", {}, String(x ?? "")) },
      { get: (tg, k) => (k in tg ? tg[k] : quiet()) }),
    actions: new Proxy(actions, { get: (tg, k) => (k in tg ? tg[k] : quiet()) }),
  };
  return h;
}
const all = (root, sel) => root.querySelectorAll(sel);
const q = (root, sel) => root.querySelector(sel);
const render = async (h) => { const r = MAPS.render(h.ctx); await tick(); return r; };
const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };
const rowOf = (root, name) => all(root, ".maprow").find(r => (r.textContent || "").includes(name));
const sent = (h, type) => h.calls.filter(c => c.type === type);
const loftRow = (root, n) => q(root, `[data-loft-row="${n}"]`);
const open = async (h) => { let root = await render(h); q(rowOf(root, "Great room scan"), '[data-lofts="open"]').click(); await settle(); return render(h); };

// ── The line: on the row of a scan with lofts only ──
{
  const h = house();
  const root = await render(h);
  check("Library: a line on the scan with lofts, and on no other row", all(root, '[data-lofts="line"]').length === 1
    && !!q(rowOf(root, "Great room scan"), '[data-lofts="line"]') && (q(rowOf(root, "Great room scan"), '[data-lofts="line"]').textContent || "").includes("2 lofts"));
  check("Library: nothing is asked of the server until the line is pressed", sent(h, "padspan_ha/scan_lofts_preview").length === 0);
}
for (const [name, o] of [["a non-administrator", { admin: false }], ["Sample", { dataMode: "sample" }], ["a wall screen", { kiosk: true }]]) {
  const root = await render(house(o));
  check(`${name}: no line`, !q(root, '[data-lofts="line"]'));
}

// ── The card: the drawing, the heights, Keep sends the name typed ──
{
  const h = house();
  let root = await open(h);
  const card = q(root, '[data-lofts="card"]');
  const pq = sent(h, "padspan_ha/scan_lofts_preview")[0];
  check("Card: opened under the scan's row, the preview asked once", !!card && sent(h, "padspan_ha/scan_lofts_preview").length === 1 && pq.map_id === "s9");
  check("Card: the preview carries the panel's words for each loft's name", JSON.stringify(pq.bases) === JSON.stringify({ 1: "Kitchen loft", 2: "Living room loft" }), pq.bases);
  const svg = q(card, '[data-lofts="drawing"]');
  check("Card: each loft drawn over the scan", !!svg && all(svg, "polygon").length === 2 && all(svg, "image").length === 1);
  check("Card: open edges solid where a railing was seen, dashed where not",
    all(svg, '[data-edge="railing"]').length === 2 && all(svg, '[data-edge="open"]').length === 1
    && String(q(svg, '[data-edge="open"]').getAttribute("style")).includes("dasharray") && !String(q(svg, '[data-edge="railing"]').getAttribute("style")).includes("dasharray"));
  const one = loftRow(card, 1);
  check("Card: each loft's height, to check with a tape, and what was seen", (one.textContent || "").includes("Loft 1, over the Kitchen")
    && (one.textContent || "").includes("2.75 m above the floor below. Check it with a tape.") && (one.textContent || "").includes("Seen: a railing, walls lower under it than beside it."));
  check("Card: where Keep puts it, the room below's height said", (one.textContent || "").includes("Keep puts it on Upper as a room named:")
    && (one.textContent || "").includes("The room below gets its full height, 5.20 m (Rises to): Great room."));
  const inp = q(one, '[data-lofts="name"]');
  check("Card: the room's name offered, to change", !!inp && inp.value === "Kitchen loft");
  inp.value = "Reading nook"; inp.dispatchEvent({ type: "input" });
  const keep = q(one, '[data-lofts="keep"]');
  check("Card: Keep ready on a lined-up scan", !!keep && !keep.disabled);
  keep.click(); await settle(); root = await render(h);
  const k = sent(h, "padspan_ha/scan_lofts_keep");
  check("Keep: sends the scan, the loft and the name typed", k.length === 1 && k[0].map_id === "s9" && k[0].loft === 1 && k[0].name === "Reading nook", k);
  const c2 = q(root, '[data-lofts="card"]');
  check("Keep: said, the house read again, the card asked again", (c2.textContent || "").includes("Kept: the room Reading nook on Upper.")
    && (c2.textContent || "").includes("Backup & Restore") && h.refreshed >= 1 && sent(h, "padspan_ha/scan_lofts_preview").length === 2);
  const u = q(loftRow(c2, 1), '[data-lofts="undo"]');
  check("Keep: a kept loft shows what it became and its Undo", !!u && (loftRow(c2, 1).textContent || "").includes("Kept: Kitchen loft on Upper."));
  u.click(); await settle(); root = await render(h);
  check("Undo: sent for that loft, and said", sent(h, "padspan_ha/scan_lofts_undo").length === 1 && sent(h, "padspan_ha/scan_lofts_undo")[0].loft === 1
    && (q(root, '[data-lofts="card"]').textContent || "").includes("Put back as it was."));
  q(loftRow(q(root, '[data-lofts="card"]'), 2), '[data-lofts="not"]').click(); await settle(); root = await render(h);
  check("Not a loft: sent, and the loft set aside with its Undo", sent(h, "padspan_ha/scan_lofts_not").length === 1 && sent(h, "padspan_ha/scan_lofts_not")[0].loft === 2
    && (loftRow(q(root, '[data-lofts="card"]'), 2).textContent || "").includes("Set aside: not a loft.") && !!q(loftRow(q(root, '[data-lofts="card"]'), 2), '[data-lofts="undo"]'));
  q(root, '[data-lofts="close"]').click(); root = await render(h);
  check("Close: the card goes", !q(root, '[data-lofts="card"]'));
}

// ── Keep sends the name shown, untouched; a kept loft whose picture changed is listed, not drawn ──
{
  const h = house();
  let root = await open(h);
  q(loftRow(q(root, '[data-lofts="card"]'), 2), '[data-lofts="keep"]').click(); await settle();
  const k = sent(h, "padspan_ha/scan_lofts_keep");
  check("Keep: the name shown is sent as it is (\"Living room loft\")", k.length === 1 && k[0].loft === 2 && k[0].name === "Living room loft", k);
}
{
  const kept = JSON.parse(JSON.stringify(S9));
  delete kept.scan.lofts[0].outline; delete kept.scan.lofts[0].edges; kept.scan.lofts[0].state = "kept";
  const h = house({ maps: [N1, kept, S2] });
  h.kept[1] = "kept";
  const root = await open(h);
  const card = q(root, '[data-lofts="card"]');
  check("A picture changed since: the kept loft listed with its Undo, only the other drawn",
    !!q(loftRow(card, 1), '[data-lofts="undo"]') && all(q(card, '[data-lofts="drawing"]'), "polygon").length === 1);
}

{
  const h = house();
  let root = await open(h);
  for (const v of ["", "  "]) {
    const inp = q(loftRow(q(root, '[data-lofts="card"]'), 1), '[data-lofts="name"]');
    inp.value = v; inp.dispatchEvent({ type: "input" });
    root = await render(h);
    const row1 = loftRow(q(root, '[data-lofts="card"]'), 1);
    check(`An emptied name (${JSON.stringify(v)}): left empty, never refilled, and Keep waits for one`,
      q(row1, '[data-lofts="name"]').value === v && q(row1, '[data-lofts="keep"]').disabled, q(row1, '[data-lofts="name"]').value);
  }
}

// ── Keep waits: not lined up, no floor at its height; a refusal said ──
{
  const h = house({ notLinedUp: true });
  const root = await open(h);
  const card = q(root, '[data-lofts="card"]');
  check("Not lined up: Keep off on every loft, the plain line said", all(card, '[data-lofts="keep"]').every(b => b.disabled)
    && (card.textContent || "").includes("Line the scan up with its plan first"));
  all(card, '[data-lofts="keep"]')[0].click(); await settle();
  check("Not lined up: a press on Keep sends nothing", sent(h, "padspan_ha/scan_lofts_keep").length === 0);
}
{
  const h = house({ noFloor: true });
  const root = await open(h);
  const one = loftRow(q(root, '[data-lofts="card"]'), 1);
  check("No floor: said with the floor above and its height, Keep off, Home Assistant's floors linked",
    (one.textContent || "").includes("No floor of the house is at this height: Upper is 3.20 m above this scan's floor.")
    && q(one, '[data-lofts="keep"]').disabled && q(one, '[data-lofts="ha-floors"]').getAttribute("href") === "/config/areas/dashboard");
}
{
  const h = house({ keepRefused: true });
  let root = await open(h);
  q(loftRow(q(root, '[data-lofts="card"]'), 1), '[data-lofts="keep"]').click(); await settle(); root = await render(h);
  check("A refusal: said in words", (q(root, '[data-lofts="card"]').textContent || "").includes("There is already a room with that name. Pick another."));
}
{
  const h = house({ feet: true });
  const root = await open(h);
  check("Feet: heights in feet and inches where the panel shows them", (loftRow(q(root, '[data-lofts="card"]'), 1).textContent || "").includes("9' ½\" above the floor below"));
}

console.log(JSON.stringify({ cases, failures }));
