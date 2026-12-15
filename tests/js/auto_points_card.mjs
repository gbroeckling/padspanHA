// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Calibration's one card about the points PadSpan took by itself from pinned beacons (views/calibration.js
// _autoPointsCard), the shipped render() under the DOM shim: who sees it, what its buttons send, that an answer ends it.
//
// Run: node tests/js/auto_points_card.mjs <www/padspan-ha dir>
// Prints one JSON line: { cases: {name: bool}, failures: [...] }.
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
install(globalThis);
let asked = [];
globalThis.confirm = (q) => { asked.push(q); return true; };
const CAL = await import(pathToFileURL(join(WWW, "views", "calibration.js")).href);
const cases = {}, failures = [];
const check = (name, ok, info) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, info }); };
const tick = () => new Promise(r => setImmediate(r));

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const quiet = () => new Proxy(() => document.createElement("span"), { get: (t, k) => k === "then" ? undefined : quiet() });

function open({ settings = {}, admin = true, auto = { beacons: 2, points: 90 }, left = { beacons: 0, points: 0 }, live = "live", tab = "results" } = {}) {
  const sent = [], toasts = [];
  const state = {
    view: "calibration", dataMode: live, _dataModeKnown: true, _calib: undefined,
    settings: { data_mode: live, beacon_auto_calibrate: true, beacon_auto_told: false, ...settings },
    live: { snapshot: { mode: live, objects: { list: [] }, ble: { radios: [] } } }, maps: { list: [] }, model: {},
    calibration: { points: Array.from({ length: 100 }, (_, i) => ({ id: "p" + i, label: "x", scanner_readings: [] })), model: {}, auto_points: auto, unpinned_auto: left },
    _calibTabRequest: tab,
  };
  const actions = {
    renderRooms: () => {}, telemetryEvent: () => {},
    settingsSet: async (p) => { sent.push(p); Object.assign(state.settings, p); return { settings: state.settings }; },
    callWS: async (p) => { if (p.type !== "padspan_ha/setup_tips") sent.push(p); return { ok: true, removed: 4 }; },
    calibrationGet: async () => state.calibration,
  };
  const ctx = {
    state, hass: { user: { is_admin: admin } },
    helpers: new Proxy({ el, helpBtn: () => el("button", {}, "?"), errorText: (e) => String(e && e.message || e), esc: (s) => String(s) }, { get: (t, k) => k in t ? t[k] : quiet() }),
    actions: new Proxy(actions, { get: (t, k) => k in t ? t[k] : quiet() }),
    toast: (m) => toasts.push(m),
  };
  const draw = () => CAL.render(ctx);
  return { state, sent, toasts, draw };
}
const all = (n, out = []) => { for (const c of n.children || []) { out.push(c); all(c, out); } return out; };
const find = (root, attr, v) => all(root).find(n => n.getAttribute && n.getAttribute(attr) === v);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ target: b }); await tick(); };

{ // A house that has them: told what they are, and that nothing changes by itself.
  const h = open(), root = h.draw(), card = find(root, "data-auto-points", "card");
  const txt = card ? card.textContent : "";
  check("told", card && txt.includes("90 of your 100 calibration points were taken by PadSpan, not by you.") && txt.includes("moving away from these points")
    && txt.includes("Nothing changes here unless you choose it.") && find(card, "data-auto-points", "stop") && find(card, "data-auto-points", "keep")
    && !find(card, "data-unpinned-auto", "remove") && h.sent.length === 0, txt);
  check("told", !/stays? (put|in one place)|static|never moves/i.test(txt), txt);
  await press(find(card, "data-auto-points", "stop"));
  check("stop", JSON.stringify(h.sent) === JSON.stringify([{ beacon_auto_calibrate: false, beacon_auto_told: true }]) && h.toasts[0].includes("The ones you have stay."), [h.sent, h.toasts]);
  check("stop", !find(h.draw(), "data-auto-points", "card"), "answered: it never comes back");
}
{ // Leave it on: nothing but the answer.
  const h = open(), card = find(h.draw(), "data-auto-points", "card");
  await press(find(card, "data-auto-points", "keep"));
  check("keep", JSON.stringify(h.sent) === JSON.stringify([{ beacon_auto_told: true }]) && h.state.settings.beacon_auto_calibrate === true
    && !find(h.draw(), "data-auto-points", "card"), h.sent);
}
{ // Already off: said, with nothing to stop.
  const card = find(open({ settings: { beacon_auto_calibrate: false } }).draw(), "data-auto-points", "card");
  check("off", card && card.textContent.includes("Auto-Cal is off here") && !find(card, "data-auto-points", "stop") && find(card, "data-auto-points", "keep"), card && card.textContent);
}
// Nobody else is told: no such points, answered, not an administrator, the demo house.
for (const [why, o] of Object.entries({ none: { auto: { beacons: 0, points: 0 } }, older: { auto: undefined }, answered: { settings: { beacon_auto_told: true } },
  household: { admin: false }, sample: { live: "sample" } })) {
  const h = open(o);
  if (why === "older") delete h.state.calibration.auto_points;
  check("nobody_else", !find(h.draw(), "data-auto-points", "card"), why);
}
{ // Leftovers of beacons no longer pinned: the Model tab's own button, asked first; on the Model tab its card has it.
  const left = { beacons: 1, points: 4 };
  const h = open({ left }), card = find(h.draw(), "data-auto-points", "card");
  check("leftovers", card.textContent.includes("4 of them are from beacons that are no longer pinned."), card.textContent);
  await press(find(card, "data-unpinned-auto", "remove"));
  check("leftovers", asked.length === 1 && h.sent.length === 1 && h.sent[0].type === "padspan_ha/calibration_unpinned_auto_remove", [asked, h.sent]);
  const root = open({ left, tab: "model" }).draw();
  check("leftovers", !find(find(root, "data-auto-points", "card"), "data-unpinned-auto", "remove") && find(root, "data-unpinned-auto", "remove"), "once on the Model tab");
}
process.stdout.write(JSON.stringify({ cases, failures }) + "\n");
