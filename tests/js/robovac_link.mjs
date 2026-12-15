// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Linking a robot vacuum's map onto a floor that already has rooms
// (views/robovac_link.js, robot_contracts.md §8 and §22), RUN against a fake
// panel context and the contract's fixtures (tests/fixtures/robot/preview_*.json,
// commit_relinked.json, vacuum_status_linked.json): the robot's map drawn over
// the floor's rooms where the fit puts it, with PadSpan's room names and the
// fit's score; the link sent as {floor_id, name, keep_rooms: true}; a map from
// a file never links; no fit (rooms or none); the owner's P10 shape (a map with
// no rooms, turned 180°); moved by hand, nudged, turned and dragged, sending
// the placement shown; read again for a robot already linked, whether its map
// moved; refusals in words; the re-fit in the block's link; the Mapping
// block's wiring (floor_id on every preview, the part loaded only there); an
// administrator's only; and German.
//
// usage: robovac_link.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_link.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
globalThis.CustomEvent = class { constructor(type, o) { this.type = type; Object.assign(this, o || {}); } };

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const L = await import(pathToFileURL(join(WWW, "views", "robovac_link.js")).href);
const VI = await import(pathToFileURL(join(WWW, "views", "vacuum_import.js")).href);
// The contract's fixtures (robot_contracts.md §13.1, §22), the same files the backend's own test builds from its handlers.
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const ticks = async (n = 6) => { for (let i = 0; i < n; i++) await tick(); };
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b, currentTarget: b }); await ticks(); };
const near = (a, b, tol = 1e-6) => Math.abs(a - b) <= tol;

// panel.js's el(), as the views get it (ctx.helpers.el).
function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) { n.setAttribute(k, String(v)); if (k === "value") n.value = String(v); }
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}

const rect = (x0, y0, x1, y1, floor = "main") => ({ type: "poly", floor_id: floor, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
// A floor with rooms for the Valetudo fixtures (preview_fit: Kitchen lands near (-3.4, 7.1) where the fit puts it),
// a circle room, and a room upstairs that is never drawn here.
const MODEL = {
  floors: [{ id: "main", name: "Main" }, { id: "upper", name: "Upper" }],
  room_geometry_m: {
    Kitchen: rect(0, 0, 4, 4), Hall: rect(-5, 6, -2, 9),
    Nook: { type: "circle", floor_id: "main", cx_m: 6, cy_m: 6, r_m: 1 },
    Office: rect(0, 0, 3, 3, "upper"),
  },
};
// The owner's P10 shape (robot_contracts.md §22): its dock sits at (7.12, -6.27) once the fit turns its map 180°.
const P10_MODEL = {
  floors: [{ id: "main", name: "Main" }],
  room_geometry_m: { "Living Room": rect(0.6, -9.2, 7.9, 1.0), Kitchen: rect(7.9, -5.9, 9.8, 0.3), Laundry: rect(7.9, -9.2, 9.8, -6.1) },
};

// Every distinct request the screens sent, for the joined check against the server's schemas (test_robovac_link.py):
// Home Assistant refuses a key its schema does not declare.
const WIRE = [];
const wire = (msg) => {
  const m = JSON.parse(JSON.stringify(msg, (k, v) => (typeof v === "string" && v.length > 200 ? v.slice(0, 200) : v)));
  if (!WIRE.some(w => JSON.stringify(w) === JSON.stringify(m))) WIRE.push(m);
};

/** The Mapping tab's context: wsCall answers from `answers` (type → answer, or a function that may throw). */
function makeCtx({ model = MODEL, status = null, answers = {}, admin = true } = {}) {
  const sent = [], toasts = [];
  const ctx = {
    sent, toasts, renders: 0,
    hass: { user: { is_admin: admin }, states: { "camera.mova_p10_map": { state: "idle" } } },
    state: { _vacuumImport: { open: true, status }, model, kioskMode: false },
    helpers: { el, errorText: (e) => `server: ${e && e.message}` },
    toast: (m, bad) => toasts.push([m, !!bad]),
    actions: {
      renderRooms: () => { ctx.renders += 1; if (ctx.onRender) ctx.onRender(); },
      mapsRefresh: async () => { sent.push({ type: "maps_refresh" }); },
      modelRefresh: async () => { sent.push({ type: "model_refresh" }); },
      wsCall: async (type, data) => {
        sent.push({ type, ...(data || {}) });
        wire({ type, ...(data || {}) });
        const a = answers[type.replace("padspan_ha/", "")];
        return typeof a === "function" ? a(data || {}) : a;
      },
    },
  };
  return ctx;
}
const fitBox = (ctx, preview, floorId = "main", name = "Robovac map") => {
  const box = el("div"), done = [];
  L.fitPart(ctx, box, preview, floorId, async (r) => { done.push(r); }, () => name);
  return { box, done };
};
const btnText = (box, label) => all(box, "button").find(b => b.textContent === label);
const btnAria = (box, label) => all(box, "button").find(b => b.getAttribute("aria-label") === label);
const mapOf = (box) => all(box, "div").find(d => d.getAttribute("data-robovac") === "fit-map");
const commits = (ctx) => ctx.sent.filter(m => m.type === "padspan_ha/vacuum_import_commit");
const viewBoxOf = (html) => (/viewBox="([^"]+)"/.exec(html) || [, ""])[1].split(" ").map(Number);

// A fit shown: the robot's map over the floor's rooms, the score, where each robot room lands; the link sent as is.
{
  const ctx = makeCtx({ answers: { vacuum_import_commit: { ...FIX("commit_relinked"), relinked: false, old_map_id: null } } });
  const pv = FIX("preview_fit");
  const { box, done } = fitBox(ctx, pv);
  const text = box.textContent, map = mapOf(box), svg = map ? map.innerHTML : "";
  check("fit-shown", text.includes("Line it up with this floor's rooms")
    && text.includes("This floor already has a plan and rooms. PadSpan lines the robovac's map up with them and keeps your rooms as they are.")
    && text.includes("Suggested fit (score 58 %): check the robovac's map against your rooms, then link it."), text);
  check("fit-shown", text.includes("Kitchen → Kitchen") && text.includes("Room 17 → Hall") && text.includes("Study → (between rooms)"), text);
  check("fit-shown", map && map.getAttribute("role") === "img" && map.getAttribute("aria-label") === "The robovac's map over this floor's rooms", map && map.attributes);
  check("fit-shown", svg.includes('<image href="data:image/png;base64,iVBORw0KGgo"') && svg.includes('width="10.15" height="7.55"')
    && svg.includes('data-robot-map="1" transform="translate(-1.62 4.05) rotate(90)"'), svg.slice(0, 900));
  // PadSpan's room names on this floor only; the circle room drawn as one; the robot's own room dashed in its frame.
  check("fit-shown", [">Kitchen<", ">Hall<", ">Nook<"].every(s => svg.includes(s)) && !svg.includes(">Office<")
    && svg.includes('<circle cx="6" cy="6" r="1"') && svg.includes('points="1.02,0.76 4.06,0.76 4.06,3.78"') && svg.includes("stroke-dasharray"), svg);
  check("fit-shown", ctx.sent.length === 0, ctx.sent);
  const link = btnText(box, "Link the robovac to this floor (keeps your rooms)");
  check("fit-shown", link && !btnText(box, "Link it again (keeps your rooms)") && !btnText(box, "Back to the suggested fit"), box.textContent);
  await press(link);
  const c = commits(ctx);
  check("fit-shown", c.length === 1 && JSON.stringify(c[0]) === JSON.stringify({ type: "padspan_ha/vacuum_import_commit", floor_id: "main", keep_rooms: true, name: "Robovac map" }), c);
  check("fit-shown", ctx.toasts.length === 1 && ctx.toasts[0][0] === "Linked: the robovac's map is lined up with this floor. Your rooms were kept." && !ctx.toasts[0][1], ctx.toasts);
  check("fit-shown", done.length === 1 && ctx.state._robotLink === null, done);
  // Another floor's preview: drawn for that floor's rooms (none here), and the commit names it.
  const c2 = makeCtx({ answers: { vacuum_import_commit: FIX("commit_relinked") } });
  const b2 = fitBox(c2, FIX("preview_fit"), "upper", "").box;
  check("fit-shown", mapOf(b2).innerHTML.includes(">Office<") && !mapOf(b2).innerHTML.includes(">Kitchen<"), mapOf(b2).innerHTML);
  await press(btnText(b2, "Link the robovac to this floor (keeps your rooms)"));
  check("fit-shown", commits(c2)[0].floor_id === "upper" && !("name" in commits(c2)[0]), commits(c2));
}

// A map from a file: the drawing and the no-link line, no link button, nothing to move.
{
  const ctx = makeCtx();
  const pv = FIX("preview_fit");
  pv.fit.linkable = false;
  const { box } = fitBox(ctx, pv);
  check("fit-not-linkable", mapOf(box) && box.textContent.includes("This map came from a file, so it can't link the robovac: read it from the robovac's address or camera to link it."), box.textContent);
  check("fit-not-linkable", !btnText(box, "Link the robovac to this floor (keeps your rooms)") && !btnText(box, "Link it again (keeps your rooms)")
    && !btnAria(box, "Move it left") && !(mapOf(box)._listeners.pointerdown || []).length, all(box, "button").map(b => b.textContent));
}

// No fit: why, with fit_needs' numbers; placed by hand, its placement is the one sent.
{
  const ctx = makeCtx({ answers: { vacuum_import_commit: FIX("commit_relinked") } });
  const { box } = fitBox(ctx, FIX("preview_no_fit"));
  const text = box.textContent;
  check("no-fit", text.includes("No fit to suggest: it needs two or more rooms on the robovac's map (1 here) and three or more on this floor (7 here), and one clear best place. Add the map picture only and line it up in Mapping → Line up floors.")
    && !mapOf(box) && text.includes("To link the robovac anyway, place its map by hand:"), text);
  await press(btnText(box, "Place it by hand"));
  const svg = mapOf(box) ? mapOf(box).innerHTML : "";
  // Unturned, its middle over the middle of the floor's rooms (x -5..7, y 0..9 → 1, 4.5; the map is 5.15 × 4.75 m).
  check("no-fit", svg.includes('transform="translate(-1.575 2.125) rotate(0)"') && box.textContent.includes("Placed by hand: check the robovac's map against your rooms, then link it.")
    && !btnText(box, "Back to the suggested fit") && box.textContent.includes("Kitchen → Kitchen"), svg.slice(0, 600) + box.textContent);
  await press(btnText(box, "Link the robovac to this floor (keeps your rooms)"));
  const c = commits(ctx)[0];
  check("no-fit", c && c.keep_rooms === true && JSON.stringify(c.fit) === JSON.stringify({ origin_x_m: -1.575, origin_y_m: 2.125, rotation_rad: 0 }), c);
  // A file with no fit: nothing to place, the no-link line.
  const pv = FIX("preview_no_fit");
  pv.read = {};
  const b2 = fitBox(makeCtx(), pv).box;
  check("no-fit", !btnText(b2, "Place it by hand") && b2.textContent.includes("This map came from a file, so it can't link the robovac"), b2.textContent);
}

// The owner's P10 shape: a robot map with no rooms of its own, fitted by the floor it covers, turned 180°.
{
  const ctx = makeCtx({ model: P10_MODEL });
  const pv = FIX("preview_fit_floor");
  const { box } = fitBox(ctx, pv);
  const svg = mapOf(box).innerHTML, text = box.textContent;
  check("fit-floor", svg.includes('transform="translate(10.645 12.593) rotate(180)"') && svg.includes('<circle data-dock="1" cx="3.525" cy="18.862"')
    && svg.includes('width="11" height="22.75"') && [">Living Room<", ">Kitchen<", ">Laundry<"].every(s => svg.includes(s)), svg.slice(0, 900));
  check("fit-floor", text.includes("Suggested fit (score 68 %)") && !all(box, "div").some(d => d.getAttribute("data-match") !== null)
    && btnText(box, "Link the robovac to this floor (keeps your rooms)"), text);
  // The field's formula for this robot (plan §16): x_m = 7.12 - x_mm/1000, y_m = y_mm/1000 - 6.27; its dock in the Living Room.
  const m = L.composeFit(pv.to_m, pv.fit);
  check("fit-floor", [[m[0], -0.001], [m[1], 0], [m[2], 7.12], [m[3], 0], [m[4], 0.001], [m[5], -6.27]].every(([a, b]) => near(a, b, 1e-5)), m);
  const dock = L.fitPoint(pv.fit, pv.dock.x_m, pv.dock.y_m);
  check("fit-floor", near(dock[0], 7.12, 1e-3) && near(dock[1], -6.27, 1e-3), dock);
  // No fit for it: said for a map with no rooms (fit_needs counts the floor's).
  const nf = { ...FIX("preview_fit_floor"), fit: null, fit_needs: { robot_rooms: 0, floor_rooms: 5 } };
  const b2 = fitBox(makeCtx({ model: P10_MODEL }), nf).box;
  check("fit-floor", b2.textContent.includes("No fit to suggest: the robovac's map has no rooms, and the floor it covers did not line up with this floor's rooms (5 here) in one clear place.")
    && btnText(b2, "Place it by hand"), b2.textContent);
}

// Moved by hand: nudged, turned about its middle, dragged; the placement shown is the one sent; back to the suggestion.
{
  const ctx = makeCtx({ answers: { vacuum_import_commit: FIX("commit_relinked") } });
  const pv = FIX("preview_fit");
  const { box } = fitBox(ctx, pv);
  check("adjust", box.textContent.includes("Not quite right? Drag the robovac's map, or nudge and turn it here.")
    && ["Turn it a quarter left", "Turn it a quarter right", "Move it left", "Move it up", "Move it down", "Move it right"].every(a => btnAria(box, a) && btnAria(box, a).getAttribute("title") === a), box.textContent);
  await press(btnAria(box, "Move it right"));
  let svg = mapOf(box).innerHTML;
  check("adjust", svg.includes('transform="translate(-1.52 4.05) rotate(90)"') && box.textContent.includes("Placed by hand:")
    && !box.textContent.includes("Suggested fit") && btnText(box, "Back to the suggested fit"), svg.slice(0, 500));
  // Worked out here once moved: the robot's Kitchen now lands in the Hall; rooms the preview doesn't list are not guessed.
  check("adjust", box.textContent.includes("Kitchen → Hall") && !box.textContent.includes("Room 17"), box.textContent);
  const before = ctx.state._robotLink.adj;
  await press(btnAria(box, "Turn it a quarter right"));
  const after = ctx.state._robotLink.adj, mid = [pv.scale_x_m / 2, pv.scale_y_m / 2];
  const a = L.fitPoint(before, ...mid), b = L.fitPoint(after, ...mid);
  check("adjust", near(a[0], b[0], 1e-9) && near(a[1], b[1], 1e-9) && near(after.rotation_rad, before.rotation_rad + Math.PI / 2, 1e-9)
    && mapOf(box).innerHTML.includes("rotate(180)"), [before, after]);
  // A drag: the map follows the pointer at the drawing's scale (metres per pixel, the box kept in proportion).
  // (the drawing's numbers are kept to the millimetre, so k is to within that)
  const map = mapOf(box), [, , vw, vh] = viewBoxOf(map.innerHTML), k = Math.max(vw / 800, vh / 600);
  const fire = async (type, x, y) => { for (const f of (map._listeners[type] || []).slice()) await f({ clientX: x, clientY: y, pointerId: 1, preventDefault() {} }); };
  await fire("pointerdown", 100, 100);
  await fire("pointermove", 180, 140);
  check("adjust", map.innerHTML.includes("rotate(180)") && near(ctx.state._robotLink.adj.origin_x_m, after.origin_x_m + 80 * k, 1e-3)
    && near(ctx.state._robotLink.adj.origin_y_m, after.origin_y_m + 40 * k, 1e-3), [ctx.state._robotLink.adj, after, k]);
  await fire("pointerup", 180, 140);
  const dragged = ctx.state._robotLink.adj;
  await press(btnText(box, "Link the robovac to this floor (keeps your rooms)"));
  const c = commits(ctx)[0];
  check("adjust", c && JSON.stringify(Object.keys(c.fit)) === '["origin_x_m","origin_y_m","rotation_rad"]'
    && near(c.fit.origin_x_m, dragged.origin_x_m, 6e-4) && near(c.fit.origin_y_m, dragged.origin_y_m, 6e-4) && near(c.fit.rotation_rad, dragged.rotation_rad, 1e-6), [c, dragged]);
  // Back to the suggestion: the server's fit and its matches again, and nothing extra sent.
  const c2 = makeCtx({ answers: { vacuum_import_commit: FIX("commit_relinked") } });
  const b2 = fitBox(c2, FIX("preview_fit")).box;
  await press(btnAria(b2, "Move it up"));
  check("adjust", mapOf(b2).innerHTML.includes("translate(-1.62 3.95)"), mapOf(b2).innerHTML.slice(0, 400));
  await press(btnText(b2, "Back to the suggested fit"));
  check("adjust", mapOf(b2).innerHTML.includes("translate(-1.62 4.05)") && b2.textContent.includes("Suggested fit (score 58 %)") && b2.textContent.includes("Room 17 → Hall"), b2.textContent);
  await press(btnText(b2, "Link the robovac to this floor (keeps your rooms)"));
  check("adjust", commits(c2).length === 1 && !("fit" in commits(c2)[0]), commits(c2));
}

// Read again for the robot already linked: its map still where it was, or moved (a new map); linked again.
{
  const status = FIX("vacuum_status_linked");
  const ctx = makeCtx({ model: P10_MODEL, status, answers: { vacuum_import_commit: FIX("commit_relinked") } });
  const { box } = fitBox(ctx, FIX("preview_fit_floor"));
  const same = all(box, "div").find(d => d.getAttribute("data-robovac") === "fit-same");
  check("relink", same && same.textContent === "Its map still sits where it was linked (within 0.1 m): nothing has moved."
    && btnText(box, "Link it again (keeps your rooms)") && !btnText(box, "Link the robovac to this floor (keeps your rooms)"), box.textContent);
  await press(btnText(box, "Link it again (keeps your rooms)"));
  check("relink", ctx.toasts[0][0] === "Linked: the robovac's map is lined up with this floor. Your rooms were kept. The robovac's earlier map stays on this floor's plans: remove it in Mapping when you no longer need it.", ctx.toasts);
  // The robot made a new map in another frame: its new map sits 2 m from where the link would put it.
  const moved = FIX("preview_fit_floor");
  moved.fit.origin_x_m += 2;
  const b2 = fitBox(makeCtx({ model: P10_MODEL, status }), moved).box;
  const warn = all(b2, "div").find(d => d.getAttribute("data-robovac") === "fit-moved");
  check("relink", warn && warn.textContent === "Its map has moved up to 2.0 m since it was linked: the robovac made a new map. Link it again so its place and runs land right.", b2.textContent);
  check("relink", near(L.linkMoved(status.link, moved, moved.fit), 2, 1e-3) && L.MOVED_M === 0.5, L.linkMoved(status.link, moved, moved.fit));
  // Another robot's map (or another kind of link), or moved by hand: nothing compared.
  const other = FIX("preview_fit_floor");
  other.read = { ...other.read, ref: "camera.other_robot_map" };
  const b3 = fitBox(makeCtx({ model: P10_MODEL, status }), other).box;
  check("relink", !b3.textContent.includes("since it was linked") && !b3.textContent.includes("nothing has moved") && btnText(b3, "Link it again (keeps your rooms)"), b3.textContent);
  check("relink", L.linkMoved({ ...status.link, format: "valetudo" }, FIX("preview_fit_floor"), FIX("preview_fit_floor").fit) === null, "another kind of link");
  await press(btnAria(b2, "Move it left"));
  check("relink", !b2.textContent.includes("since it was linked"), b2.textContent);
}

// Refusals: the link part's own codes in words; the rest the server's sentence; the button back.
{
  const refuse = (code, message) => () => { throw Object.assign(new Error(message), { code }); };
  for (const [code, words] of [["no_fit", "Read the robovac's map again for this floor first: the fit shown is for another floor, or has gone."],
    ["no_link", "This map came from a file, so it can't link the robovac: read it from the robovac's address or camera to link it."],
    ["floor_not_empty", "server: This floor already has maps or rooms"]]) {
    const ctx = makeCtx({ answers: { vacuum_import_commit: refuse(code, code === "floor_not_empty" ? "This floor already has maps or rooms" : "English") } });
    const { box, done } = fitBox(ctx, FIX("preview_fit"));
    await press(btnText(box, "Link the robovac to this floor (keeps your rooms)"));
    const b = btnText(box, "Link the robovac to this floor (keeps your rooms)");
    check("refused", ctx.toasts.length === 1 && ctx.toasts[0][0] === words && ctx.toasts[0][1] === true && done.length === 0
      && b && b.getAttribute("disabled") === null && ctx.state._robotLink, [code, ctx.toasts]);
  }
  check("refused", Object.keys(L.LINK_REFUSED).sort().join() === "no_fit,no_link", Object.keys(L.LINK_REFUSED));
}

// The block's link: how it was lined up; Re-fit reads the robot's map again from where the link reads it, for its floor.
{
  const status = FIX("vacuum_status_linked");
  const runs = [];
  const ctx = makeCtx({ model: P10_MODEL, status });
  const box = el("div");
  L.refitPart(ctx, box, status.link, (a) => runs.push(a));
  check("refit", box.textContent.includes("Lined up with the rooms of Main, score 68 %.")
    && box.textContent.includes("If the robovac made a new map, read it again and line it up with its floor; your rooms stay.") && runs.length === 0, box.textContent);
  await press(btnText(box, "Re-fit the robovac's map"));
  check("refit", JSON.stringify(runs) === '[{"entity_id":"camera.mova_p10_map","floor_id":"main"}]', runs);
  // A robot running Valetudo, lined up by hand: its address; a link from an empty floor says nothing of a fit.
  const r2 = [], b2 = el("div");
  L.refitPart(ctx, b2, { ...status.link, read: "url", ref: "http://192.168.1.50/api/v2/robot/state/map", floor_id: "upper", fit: { origin_x_m: 1, origin_y_m: 2, rotation_rad: 0, score: null } }, (a) => r2.push(a));
  await press(btnText(b2, "Re-fit the robovac's map"));
  check("refit", b2.textContent.includes("Lined up with the rooms of upper by hand.") && JSON.stringify(r2) === '[{"url":"http://192.168.1.50/api/v2/robot/state/map","floor_id":"upper"}]', [b2.textContent, r2]);
  const b3 = el("div");
  L.refitPart(ctx, b3, { ...status.link, kept_rooms: undefined, fit: undefined }, () => {});
  check("refit", !b3.textContent.includes("Lined up") && btnText(b3, "Re-fit the robovac's map"), b3.textContent);
  // A link that reads nothing again (no source): no button.
  const b4 = el("div");
  L.refitPart(ctx, b4, { ...status.link, read: null, ref: null }, () => {});
  check("refit", !btnText(b4, "Re-fit the robovac's map"), b4.textContent);
  // Asked for by the robot's card: it reads at once, once.
  const r5 = [], c5 = makeCtx({ model: P10_MODEL, status });
  c5.state._vacuumImport.refit = true;
  L.refitPart(c5, el("div"), status.link, (a) => r5.push(a));
  L.refitPart(c5, el("div"), status.link, (a) => r5.push(a));
  check("refit", r5.length === 1 && c5.state._vacuumImport.refit === false, r5);
}

// An administrator's only: nothing drawn, nothing sent.
{
  const ctx = makeCtx({ admin: false, status: FIX("vacuum_status_linked") });
  const { box } = fitBox(ctx, FIX("preview_fit"));
  const b2 = el("div");
  L.refitPart(ctx, b2, FIX("vacuum_status_linked").link, () => {});
  check("not-admin", box.children.length === 0 && b2.children.length === 0 && ctx.sent.length === 0, [box.textContent, b2.textContent]);
}

// The Mapping block: floor_id on every preview; the fit part only for a floor with rooms; the re-fit in its link, and
// the card's request (panel.js ?robot=refit) read through at once.
{
  let wrap = null;
  const reads = [];
  const ctx = makeCtx({
    answers: {
      vacuum_status: FIX("vacuum_status_linked"), vacuum_cal_pending_list: { pending: [] },
      vacuum_import_preview: (d) => { reads.push(d); return d.url ? FIX("preview_fit") : FIX("preview_fit_floor"); },
    },
  });
  ctx.state._vacuumImport = { open: true, preview: null, status: null, pending: null, busy: false };
  ctx.onRender = () => { wrap = VI.vacuumImportBlock(ctx, "main"); };
  ctx.onRender();
  const url = all(wrap, "input").find(i => i.getAttribute("type") === "text" && String(i.getAttribute("placeholder")).startsWith("Valetudo address"));
  url.value = "http://192.168.1.50";
  await press(btnText(wrap, "Read"));
  await ticks(10);
  check("block", reads.length === 1 && reads[0].url === "http://192.168.1.50" && reads[0].floor_id === "main", reads);
  const part = () => all(wrap, "div").find(d => d.getAttribute("data-robovac") === "fit");
  check("block", part() && part().textContent.includes("Line it up with this floor's rooms") && btnText(wrap, "Add the picture only, without linking the robovac, on Main"), wrap.textContent.slice(0, 400));
  // An empty floor: today's import, no fit part.
  ctx.state._vacuumImport.preview = { ...FIX("preview_fit"), floor: { id: "main", empty: true }, fit: undefined };
  ctx.onRender();
  await ticks(10);
  check("block", !part(), "no fit part on an empty floor");
  // Sent by the card: the block reads its status, then the robot's map again for the link's floor, at once.
  const c2 = makeCtx({
    answers: {
      vacuum_status: FIX("vacuum_status_linked"), vacuum_cal_pending_list: { pending: [] },
      vacuum_import_preview: (d) => { reads.push(d); return FIX("preview_fit_floor"); },
    },
  });
  c2.state._vacuumImport = { open: true, refit: true };
  let w2 = null;
  c2.onRender = () => { w2 = VI.vacuumImportBlock(c2, "upper"); };
  c2.onRender();
  await ticks(20);
  const types = c2.sent.map(m => m.type.replace("padspan_ha/", ""));
  check("block", types[0] === "vacuum_status" && types.includes("vacuum_import_preview") && types.filter(t => t === "vacuum_status").length === 1, types);
  const last = reads[reads.length - 1];
  check("block", last.entity_id === "camera.mova_p10_map" && last.floor_id === "main" && c2.state._vacuumImport.previewFloor === "main"
    && c2.state._vacuumImport.refit === false, [last, c2.state._vacuumImport.previewFloor]);
  // The fit is drawn for the link's floor (Main), though the Rooms card shows another, and Link it again sends Main.
  const p2 = all(w2, "div").find(d => d.getAttribute("data-robovac") === "fit");
  check("block", p2 && btnText(p2, "Link it again (keeps your rooms)") && p2.textContent.includes("nothing has moved"), p2 && p2.textContent);
}

// Set up on a real house (2026-11-29): on a floor with rooms the picture alone is not the button that stands out and
// adds no rooms unless ticked; on an empty floor it is today's import; the camera picked stays picked; a link whose
// live place is off says what it is for.
{
  let wrap = null;
  const ctx = makeCtx({ answers: { vacuum_status: FIX("vacuum_status_linked"), vacuum_cal_pending_list: { pending: [] } } });
  ctx.state._vacuumImport = { open: true, preview: FIX("preview_fit"), previewFloor: "main", status: FIX("vacuum_status_linked"), pending: [], busy: false };
  ctx.onRender = () => { wrap = VI.vacuumImportBlock(ctx, "main"); };
  ctx.onRender();
  await ticks(10);
  const add = () => all(wrap, "button").find(b => b.getAttribute("data-vacuum") === "add-map");
  const roomsBox = () => all(wrap, "input").find(i => i.getAttribute("type") === "checkbox" && i.parentNode && String(i.parentNode.textContent).includes("Add its rooms"));
  check("block-setup", add() && add().textContent === "Add the picture only, without linking the robovac, on Main" && !add().className.includes("primary")
    && roomsBox() && roomsBox().checked === false, [add() && add().className, roomsBox() && roomsBox().checked]);
  ctx.state._vacuumImport.preview = { ...FIX("preview_fit"), floor: { id: "main", empty: true }, fit: undefined };
  ctx.onRender();
  await ticks(10);
  check("block-setup", add() && add().textContent === "Add as a new map on Main" && add().className.includes("primary") && roomsBox().checked === true,
    add() && add().textContent);
  // The camera: what was picked (or handed on by the robot's card) is selected, and a change is kept.
  ctx.state._vacuumImport.cam = "camera.mova_p10_map";
  ctx.onRender();
  const sel = () => all(wrap, "select")[0];
  check("block-setup", sel().value === "camera.mova_p10_map", sel().value);
  ctx.state._vacuumImport.cam = "camera.gone";
  ctx.onRender();
  check("block-setup", sel().value !== "camera.gone", sel().value);
  // Live on: no hint; off after a link: the hint.
  const hint = () => all(wrap, "span").find(s => s.getAttribute("data-vacuum") === "live-hint");
  check("block-setup", !hint(), "no hint while live is on");
  ctx.state._vacuumImport.status = { ...FIX("vacuum_status_linked"), link: { ...FIX("vacuum_status_linked").link, enabled: false } };
  ctx.onRender();
  check("block-setup", hint() && hint().textContent === "Tick this to see the robovac on the Atlas. The Beacon improvement program on its card needs it too.",
    hint() && hint().textContent);
}

// Roborock Custom Map's map (an image entity with calibration_points, 2026-12-06): offered with the maps, read like a
// camera; Roborock's own map image (no calibration_points) is not offered. Linked from it, no live box: its picture
// never says where the robot is. Its fit preview never asks the cameras' map-data proxy; a camera's still does.
{
  let wrap = null;
  const S0 = FIX("vacuum_status_linked");
  const lk = { ...S0.link, enabled: false, ref: "image.s7_home_custom", vacuum_entity: "vacuum.s7" };
  const ctx = makeCtx({ answers: { vacuum_import_preview: null } });
  ctx.hass.states = { "camera.front_door": { state: "idle", attributes: {} }, "camera.mova_p10_map": { state: "idle" },
    "image.s7_home_custom": { state: "2026-12-06T09:40:00+00:00", attributes: { calibration_points: [] } },
    "image.s7_home": { state: "2026-12-06T09:41:00+00:00", attributes: { entity_picture: "/api/image_proxy/image.s7_home" } } };
  ctx.state._vacuumImport = { open: true, preview: null, status: { ...S0, link: lk, live: null }, pending: [], busy: false,
    cam: "image.s7_home_custom" };
  ctx.onRender = () => { wrap = VI.vacuumImportBlock(ctx, "main"); };
  ctx.onRender();
  await ticks(10);
  const opts = all(all(wrap, "select")[0], "option").map(o => o.getAttribute("value"));
  check("block-image", JSON.stringify(opts) === JSON.stringify(["", "camera.mova_p10_map", "image.s7_home_custom", "camera.front_door"])
    && all(wrap, "select")[0].value === "image.s7_home_custom", opts);
  await press(all(wrap, "button").find(b => b.textContent === "Read camera"));
  const asked = ctx.sent.filter(m => m.type === "padspan_ha/vacuum_import_preview");
  check("block-image", asked.length === 1 && asked[0].entity_id === "image.s7_home_custom" && asked[0].floor_id === "main", asked);
  const span = (k) => all(wrap, "span").find(x => x.getAttribute("data-vacuum") === k);
  const liveBox = all(wrap, "label").find(l => String(l.textContent).includes("Show the robovac live"));
  check("block-image", span("no-live") && span("no-live").textContent === "Its map picture doesn't say where the robovac is, so it can't be shown live on the maps."
    && !span("live-hint") && !liveBox, wrap.textContent);
  // A camera's link keeps its live box, as before.
  ctx.state._vacuumImport.status = { ...S0, link: { ...S0.link, enabled: false } };
  ctx.onRender();
  check("block-image", !span("no-live") && span("live-hint") && all(wrap, "label").some(l => String(l.textContent).includes("Show the robovac live")), wrap.textContent);
  // The fit preview: the map-data proxy for a camera read from its attributes, never for an image entity.
  const urls = [];
  const fctx = makeCtx();
  fctx.hass.fetchWithAuth = async (u) => { urls.push(u); return { ok: false }; };
  for (const ref of ["image.s7_home_custom", "camera.mova_p10_map"]) {
    L.fitPart(fctx, el("div"), { ...FIX("preview_fit"), read: { read: "camera_attrs", ref, format: "attrs" } }, "main", async () => {}, () => "Robovac map");
    fctx.state._robotLink = null;
  }
  await ticks(4);
  check("block-image", JSON.stringify(urls) === JSON.stringify(["/api/camera_map_data_proxy/camera.mova_p10_map"]), urls);
}

// In German.
{
  const lang = await I.useLanguage({ language: "de" }, ["robot"]);
  const ctx = makeCtx({ status: null });
  const { box } = fitBox(ctx, FIX("preview_fit"));
  const de = box.textContent;
  check("german", lang === "de" && de.includes("An den Räumen dieser Etage ausrichten") && de.includes("Vorgeschlagene Anpassung (Wert 58 %)")
    && de.includes("Study → (zwischen Räumen)") && btnText(box, "Saugroboter mit dieser Etage verknüpfen (deine Räume bleiben)")
    && btnAria(box, "Nach rechts schieben") && !de.includes("Suggested fit"), de);
  const nf = fitBox(makeCtx(), FIX("preview_no_fit")).box.textContent;
  check("german", nf.includes("Keine Anpassung vorzuschlagen") && nf.includes("(hier 1)") && nf.includes("(hier 7)"), nf);
  const b2 = el("div");
  L.refitPart(makeCtx({ model: P10_MODEL }), b2, FIX("vacuum_status_linked").link, () => {});
  check("german", btnText(b2, "Karte des Saugroboters neu anpassen") && b2.textContent.includes("An den Räumen von Main ausgerichtet, Wert 68 %."), b2.textContent);
  check("german", L.LINK_REFUSED.no_fit().startsWith("Lies die Karte des Saugroboters zuerst noch einmal"), L.LINK_REFUSED.no_fit());
  await I.useLanguage({ language: "en" }, ["robot"]);
}

console.log(JSON.stringify({ cases, failures, wire: WIRE }));
