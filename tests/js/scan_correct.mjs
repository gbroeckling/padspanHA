// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A room scan corrects its floor's plan (views/scan_correct.js) RUN under the DOM shim with panel.js's own el(), through
// the real Mapping view (views/maps.js), against a fake server shaped as scan_correct.py answers: the line on the scan's
// row and on its floor's plan's row, none elsewhere; the card says how far off each direction is and the room's two
// sizes, draws the scan over the traced room, and changes nothing until an outline is chosen and the button pressed;
// apply and Undo send exactly what the server takes; a refusal and a scan with no room are said; the robovac's points
// are said to stay; the "size looks wrong" note is quiet on a consistent plan and speaks on a stretched one or one with
// another floor's exact size; nothing for a non-admin, in Sample or on a wall screen.
//
// usage: scan_correct.mjs <www/padspan-ha dir>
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
const SC = await import(pathToFileURL(join(WWW, "views", "scan_correct.js")).href);
const RP = await import(pathToFileURL(join(WWW, "views", "rough_plan.js")).href);

const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const quiet = () => new Proxy(() => document.createElement("span"), {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive || k === "toString" ? () => "" : quiet()),
  apply: () => document.createElement("span"),
});

// The made-up house of tests/test_scan_correct.py: plan n1 (1000 x 800 px, 10 x 8 m) with its kitchen traced 4 x 3 m;
// the scan s1 of it (3.4 x 2.4 m, a bay on one side); a plan of another floor; a plan of the main floor with no rooms.
const KITCHEN = [[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]];
const N1 = { id: "n1", name: "Main plan", floor_id: "main", created: "2026-01-01", image: { width: 1000, height: 800 }, receivers: [], room_bounds: { Kitchen: { type: "poly", points: KITCHEN } } };
const S1 = { id: "s1", name: "Kitchen scan", floor_id: "main", kind: "scan", created: "2026-12-18", image: { width: 340, height: 280 }, receivers: [], room_bounds: {},
  scan: { rooms: [{ name: "Kitchen", points: [[0, 0], [1, 0], [1, 0.857], [0, 0.857]] }], corners: [] } };
const UP = { id: "u1", name: "Upper plan", floor_id: "upper", created: "2026-01-02", image: { width: 1000, height: 800 }, receivers: [], room_bounds: { Den: { type: "poly", points: KITCHEN } } };
const BARE = { id: "b1", name: "Bare plan", floor_id: "main", created: "2026-01-03", image: { width: 1000, height: 800 }, receivers: [], room_bounds: {} };
const TFS = { n1: { scale_x_m: 10, scale_y_m: 8 }, s1: { scale_x_m: 3.4, scale_y_m: 2.8 }, u1: { scale_x_m: 10, scale_y_m: 8 }, b1: { scale_x_m: 10, scale_y_m: 8 } };

function preview(p, o, h) {
  if (o.noRoom) return { ok: true, rooms: [], map_id: null, room: null, undo: null, message: "No plan of this floor has a room traced that this scan could be." };
  const chosen = p.outline || null, done = h.applied;
  return {
    ok: true, rooms: [{ map_id: "n1", plan: "Main plan", room: "Kitchen", score: 6.9, suggested: true }], map_id: "n1", plan: "Main plan", room: "Kitchen", floor_id: "main",
    fit: done ? { factor: [1, 1], how: "measured", why_one: null, room_m: { scan: [3.4, 2.4], plan: [3.4, 2.4] }, scan_rect: [3.4, 2.4] }
      : { factor: [0.85, 0.8], how: "measured", why_one: null, room_m: { scan: [3.4, 2.4], plan: [4, 3] }, scan_rect: [3.4, 2.4], match: 0.94, fits_both_ways: true },
    outline: { kind: "stepped", step_m: 0.4, along_m: 1, side_m: 3.4, options: ["drawn", "rectangle", "scanned"], chosen },
    changes: { rooms: 1, receivers: 1, points: 2, devices: 2, walls: 1, beacons: 1, zones: 2, furniture: 1, openings: 1 }, shift_m: 0.98,
    already: !!done, kept: { robovac_points: 3 },
    overlay: { crop: [0.05, 0.08, 0.55, 0.55], drawn: KITCHEN, rectangle: [[0.13, 0.155], [0.47, 0.155], [0.47, 0.455], [0.13, 0.455]],
      scanned: [[0.13, 0.155], [0.47, 0.155], [0.47, 0.455], [0.35, 0.455], [0.35, 0.505], [0.25, 0.505], [0.25, 0.455], [0.13, 0.455]] },
    undo: done ? { map_id: "n1", plan: "Main plan", room: "Kitchen", at: "2026-12-20T10:00:00Z" } : null,
  };
}

function house(o = {}) {
  const calls = [], renders = { n: 0 }, h = { calls, renders, applied: false };
  const state = {
    complexity: o.complexity || "advanced", mapsTab: "library", dataMode: o.dataMode || "live", view: "maps", kioskMode: !!o.kiosk,
    settings: { setup_progress: {} }, _mapsLoaded: true, _modelLoaded: true, calibration: { points: [] },
    maps: { list: JSON.parse(JSON.stringify(o.maps || [N1, S1, UP, BARE])) },
    model: { floors: [{ id: "main", floor_id: "main", name: "Main" }, { id: "upper", floor_id: "upper", name: "Upper" }], map_transforms: JSON.parse(JSON.stringify(o.tfs || TFS)), areas: [] },
  };
  h.state = state;
  const server = {
    "padspan_ha/scan_correct_preview": (p) => preview(p, o, h),
    "padspan_ha/scan_correct_apply": (p) => {
      if (o.applyFails) return { ok: false, code: "backup_failed", message: "The safety backup couldn't be made, so nothing was changed." };
      h.applied = true;
      return { ok: true, moved: { rooms: 1, receivers: 1, points: 2, devices: 2, walls: 1, beacons: 1, zones: 2, furniture: 1, openings: 1 }, backup_id: "bk_1",
        plan_m: { now: [10, 8], new: [8.5, 6.4] }, map_id: p.map_id, room: p.room };
    },
    "padspan_ha/scan_correct_undo": () => { h.applied = false; return { ok: true, put_back: 14, left_as_is: 0, backup_id: "bk_2" }; },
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

// ── The line: on the scan's row and its floor's plan's, nowhere else ──
{
  const h = house();
  const root = await render(h);
  const lines = all(root, '[data-scanfix="line"]');
  check("Library: a line on the scan's row and on its floor's plan's row, two in all", lines.length === 2
    && !!q(rowOf(root, "Kitchen scan"), '[data-scanfix="line"]') && !!q(rowOf(root, "Main plan"), '[data-scanfix="line"]'), lines.map(l => l.textContent));
  check("Library: none on another floor's plan, or on a plan with no room traced",
    !q(rowOf(root, "Upper plan"), '[data-scanfix="line"]') && !q(rowOf(root, "Bare plan"), '[data-scanfix="line"]'));
  check("Library: nothing is asked of the server until the line is pressed", sent(h, "padspan_ha/scan_correct_preview").length === 0);
  check("Library: the size note is quiet on every consistent plan", all(root, '[data-scanfix="size-note"]').length === 0);
}
for (const [name, o] of [["a non-administrator", { admin: false }], ["Sample", { dataMode: "sample" }], ["a wall screen", { kiosk: true }]]) {
  const h = house(o);
  const root = await render(h);
  check(`${name}: no line and no note`, !q(root, '[data-scanfix="line"]') && !q(root, '[data-scanfix="size-note"]'));
}

// ── The card: how far off, the drawing, the outline, what moves; nothing until pressed ──
{
  const h = house();
  let root = await render(h);
  q(rowOf(root, "Main plan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const card = q(root, '[data-scanfix="card"]');
  const text = card ? card.textContent : "";
  check("Card: opened under the row it was opened from, asking only for the scan", !!card && !!q(rowOf(root, "Main plan"), '[data-scanfix="card"]')
    && JSON.stringify(sent(h, "padspan_ha/scan_correct_preview")) === JSON.stringify([{ type: "padspan_ha/scan_correct_preview", scan_id: "s1" }]), h.calls);
  check("Card: each direction in %", text.includes("Across: the plan is 18% too big.") && text.includes("Down: the plan is 25% too big."), text);
  check("Card: the room by the scan against by the plan", text.includes("The room by the scan: 3.4 m by 2.4 m. As the plan has it now: 4.0 m by 3.0 m."), text);
  const svg = q(card, '[data-scanfix="drawing"]');
  check("Card: the scan drawn over the traced room, on the plan's picture", !!svg && all(svg, "polygon").length === 2 && all(svg, "image").length === 1
    && svg.getAttribute("viewBox") === "50.0 64.0 500.0 376.0", svg && svg.getAttribute("viewBox"));
  check("Card: the three outlines offered, none chosen for the owner", ["rectangle", "scanned", "drawn"].every(k => !!q(card, `[data-scanfix="outline-${k}"]`))
    && !all(card, 'input[type="radio"]').some(r => r.checked) && text.includes("With its step: 0.4 m out, along 1.0 m."), text);
  check("Card: what moves, counted by kind", (q(card, '[data-scanfix="moves"]') || {}).textContent ===
    "1 room outline1 receiver2 calibration points (their places; their readings stay)2 lights and sensors1 signal wall1 fixed beacon2 sub-zones1 piece of furniture1 door or window",
    (q(card, '[data-scanfix="moves"]') || {}).textContent);
  check("Card: the robovac's points said to stay", text.includes("3 points the robovac recorded stay where its own map put them"), text);
  const go = q(card, '[data-scanfix="apply"]');
  check("Card: the button waits for an outline", !!go && go.disabled === true && text.includes("Choose the room's outline first."));
  go.click();
  await settle();
  check("Card: pressed without an outline, nothing is sent", sent(h, "padspan_ha/scan_correct_apply").length === 0);

  const rect = q(card, '[data-scanfix="outline-rectangle"]');
  rect.checked = true;
  rect.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  const pv = sent(h, "padspan_ha/scan_correct_preview");
  check("Card: choosing an outline asks again with it", pv.length === 2 && JSON.stringify(pv[1]) === JSON.stringify(
    { type: "padspan_ha/scan_correct_preview", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle" }), pv);
  const go2 = q(root, '[data-scanfix="apply"]');
  check("Card: the button is ready once an outline is chosen", !!go2 && !go2.disabled);
  go2.click();
  await settle();
  root = await render(h);
  check("Apply: exactly what the server takes", JSON.stringify(sent(h, "padspan_ha/scan_correct_apply")) === JSON.stringify(
    [{ type: "padspan_ha/scan_correct_apply", scan_id: "s1", map_id: "n1", room: "Kitchen", outline: "rectangle" }]), h.calls);
  const after = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Apply: says the plan's new size and what moved, and where the backup is", after.includes("Corrected: the plan is now 8.5 m by 6.4 m.")
    && after.includes("12 things on it moved with it.") && after.includes("Manage → Data → Backup & Restore") && h.refreshed === 1, after);
  check("Apply: read again, the plan has the size the scan says, and Undo is offered", after.includes("This plan already has the size this scan says.")
    && !q(root, '[data-scanfix="apply"]') && !!q(root, '[data-scanfix="undo"]'), after);
  q(root, '[data-scanfix="undo"]').click();
  await settle();
  root = await render(h);
  check("Undo: the plan's own, once", JSON.stringify(sent(h, "padspan_ha/scan_correct_undo")) === JSON.stringify([{ type: "padspan_ha/scan_correct_undo", map_id: "n1" }]));
  const undone = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Undo: said, and the correction offered again", undone.includes("Put back as it was.") && !!q(root, '[data-scanfix="apply"]') && !q(root, '[data-scanfix="undo"]'), undone);
}
{
  const h = house({ applyFails: true });
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const r = q(root, '[data-scanfix="outline-scanned"]');
  r.checked = true; r.dispatchEvent(new Event("change"));
  await settle();
  root = await render(h);
  q(root, '[data-scanfix="apply"]').click();
  await settle();
  root = await render(h);
  const text = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("Refused: the server's words said, the button still there", text.includes("The safety backup couldn't be made, so nothing was changed.") && !!q(root, '[data-scanfix="apply"]'), text);
}
{
  const h = house({ noRoom: true });
  let root = await render(h);
  q(rowOf(root, "Kitchen scan"), '[data-scanfix="open"]').click();
  await settle();
  root = await render(h);
  const text = (q(root, '[data-scanfix="card"]') || {}).textContent || "";
  check("No room: said plainly, no button to press", text.includes("No plan of this floor has a room traced that this scan could be.") && !q(root, '[data-scanfix="apply"]'), text);
}

// ── The size note ──
{
  const tf = (sx, sy) => ({ scale_x_m: sx, scale_y_m: sy });
  const A = { id: "a", name: "Main", floor_id: "main", image: { width: 1131, height: 1600 } };
  const B = { id: "b", name: "Upper", floor_id: "upper", image: { width: 840, height: 1015 } };
  const both = { a: tf(10.0364, 14.1983), b: tf(10.0364, 14.1983) };
  check("Size note: quiet on a plan whose metre is the same share of its picture both ways", SC.sizeLooksWrong(A, [A], { a: tf(10.0364, 14.1983) }) === null);
  check("Size note: quiet on a plan 10 % off (inside the margin)", SC.sizeLooksWrong(A, [A], { a: tf(10.0364, 14.1983 * 1.1) }) === null);
  const w = SC.sizeLooksWrong(B, [A, B], both);
  check("Size note: a plan given another floor's size, its picture another shape, is said (17 % across)", w && w.why === "pixels" && Math.round(w.off * 100) === 17 && w.across === true, w);
  check("Size note: the plan whose size was copied is not", SC.sizeLooksWrong(A, [A, B], both) === null);
  const B2 = { ...B, image: { width: 761, height: 1015 } };
  const same = SC.sizeLooksWrong(B2, [A, B2], { a: both.a, b: tf(10.0364, 14.1983) });
  check("Size note: exactly another floor's size, a little off square: said, naming that plan", same && same.why === "same" && same.other === "Main", same);
  check("Size note: never on a scan, a sketch or a blank floor", ["scan", "sketch", "blank"].every(k => SC.sizeLooksWrong({ ...B, kind: k }, [A, B], both) === null));
  check("Size note: never on a plan with no scale", SC.sizeLooksWrong(B, [A, B], { a: both.a }) === null);

  const h = house({ maps: [A, B], tfs: both });
  let root = await render(h);
  const notes = all(root, '[data-scanfix="size-note"]');
  check("Size note: on the Library, on that plan's row only", notes.length === 1 && !!q(rowOf(root, "Upper"), '[data-scanfix="size-note"]')
    && notes[0].textContent.includes("a metre takes 17% more of its picture across than down."), notes.map(n => n.textContent));
  q(notes[0], '[data-scanfix="note-scan"]').click();
  check("Size note: Scan a room opens the room scan's walk-through", RP.walking(h.ctx));
  const h2 = house({ maps: [A, B], tfs: both });
  root = await render(h2);
  q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-measure"]').click();
  await settle();
  check("Size note: Measure opens the plan in Edit", h2.state.mapsTab === "edit" && h2.state.activeMapId === "b", [h2.state.mapsTab, h2.state.activeMapId]);
  const h3 = house({ maps: [A, B, { ...S1, floor_id: "upper" }], tfs: { ...both, s1: TFS.s1 } });
  root = await render(h3);
  check("Size note: with a scan of its floor in but no room traced to match it to, it still offers to scan",
    !!q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-scan"]') && !q(root, '[data-scanfix="note-check"]'));
  const h4 = house({ maps: [A, { ...B, room_bounds: { Den: { type: "poly", points: KITCHEN } } }, { ...S1, floor_id: "upper" }], tfs: { ...both, s1: TFS.s1 } });
  root = await render(h4);
  q(q(root, '[data-scanfix="size-note"]'), '[data-scanfix="note-check"]').click();
  await settle();
  root = await render(h4);
  check("Size note: with a room traced and a scan in, it checks the plan against it, the card under that plan",
    !!q(rowOf(root, "Upper"), '[data-scanfix="card"]') && sent(h4, "padspan_ha/scan_correct_preview").length === 1);
}
check("Words: each direction, both ways and within 1 %", SC.offWords("across", 0.8797) === "Across: the plan is 14% too big." && SC.offWords("down", 1.25) === "Down: the plan is 20% too small."
  && SC.offWords("both", 0.996) === "Both ways: the plan is right, within 1%.", [SC.offWords("across", 0.8797), SC.offWords("down", 1.25), SC.offWords("both", 0.996)]);

console.log(JSON.stringify({ cases, failures }));
