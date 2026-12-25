// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Mapping → Library → Delete: one press at a time (the review of 2026-12-24: a double-clicked Delete made two
// calibration backups). The real view, opened from the Library's own Delete button, in each of its three dialogs (a
// map with nothing on it; a map with data and no other plan on its floor; a map with data and another plan to take it
// to). For every button in the dialog that deletes: pressed, its call runs and does not answer yet; meanwhile every
// button that deletes is off, and a press of any of them sends nothing (the shim's click() fires on a disabled button,
// as a click already queued does in a browser, so the dialog's own guard is what is tested); Cancel stays on. The
// server refuses: the dialog stays open, every one is on again, and a press sends one call. The call goes through:
// the dialog closes.
//
// Run:  node tests/js/maps_delete_presses.mjs <views dir>
// Prints one JSON line: { "<check>": { ok, detail } }.

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const VIEWS_DIR = process.argv[2];
install(globalThis);

const results = {};
const check = (name, ok, detail) => { results[name] = { ok: !!ok, detail: ok ? undefined : detail }; };

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const quiet = () => new Proxy(() => document.createElement("span"), {
  get: (_t, k) => (k === "then" ? undefined : k === Symbol.toPrimitive || k === "toString" ? () => "" : quiet()),
  apply: () => document.createElement("span"),
});

function walk(node, pred, out = []) {
  if (pred(node)) out.push(node);
  for (const c of node.childNodes || []) walk(c, pred, out);
  return out;
}
const textOf = (n) => (n.textContent || "").trim();
// The shim's flush runs queued frames and timers; a press's call settling is a promise, so a real turn of the loop too.
const settle = async () => { await flush(); await new Promise((r) => globalThis._realSetTimeout(r, 0)); };
const isButton = (n) => n.tagName === "BUTTON";

// A server call that answers when the test says: refused (rejects) or done (resolves).
function held() {
  let answer;
  const p = new Promise((ok, no) => { answer = { ok, no }; });
  return { p, answer };
}

function makeCtx(maps, log) {
  const state = {
    complexity: "advanced", mapsTab: "library", settings: {}, dataMode: "live", view: "maps",
    maps: { list: maps },
    model: { floors: [{ id: "main", name: "Main", level: 0 }], map_transforms: {} },
  };
  const ctx = { state, modal: null, pending: [] };
  const call = (kind) => (...args) => {
    const h = held();
    log.push([kind, ...args]);
    ctx.pending.push(h);
    return h.p;
  };
  const actions = {
    mapsDelete: call("delete"),
    mapsDeleteMigrate: call("migrate"),
    openModal: (title, body) => { ctx.modal = body; log.push(["open", title]); },
    closeModal: () => { log.push(["close"]); },
    mapsSetActive: () => {}, renderRooms: () => {}, wsCall: async () => ({}), callWS: async () => ({}),
  };
  Object.assign(ctx, {
    hass: { states: {} },
    helpers: new Proxy({ el, esc: (s) => String(s ?? ""), helpBtn: () => el("button", {}, "?"),
      mapImageUrl: () => "/x.png", pill: (t) => el("span", {}, String(t ?? "")), errorText: (e) => String(e && e.message || e) },
      { get: (t, k) => (k in t ? t[k] : quiet()) }),
    actions: new Proxy(actions, { get: (t, k) => (k in t ? t[k] : quiet()) }),
    toast: (m, isErr) => log.push(["toast", String(m), !!isErr]),
  });
  return ctx;
}

const PLAN = { image: { width: 800, height: 600 }, floor_id: "main", stack: { z_level: 0 } };
const SHAPES = {
  "a map with nothing on it": [{ id: "m1", name: "Spare", ...PLAN, receivers: [], room_bounds: {} }],
  "a map with data and no other plan on its floor": [
    { id: "m1", name: "Main", ...PLAN, receivers: [{ id: "r1", source: "rx1", x: 0.5, y: 0.5 }], room_bounds: {} }],
  "a map with data and another plan to take it to": [
    { id: "m1", name: "Main", ...PLAN, receivers: [{ id: "r1", source: "rx1", x: 0.5, y: 0.5 }], room_bounds: {} },
    { id: "m2", name: "Main again", ...PLAN, receivers: [], room_bounds: {} }],
};

const view = await import(pathToFileURL(join(VIEWS_DIR, "maps.js")).href);

/** The dialog of `maps[0]`, opened from the Library's Delete button as the owner opens it. */
async function openDialog(maps, log) {
  const ctx = makeCtx(maps, log);
  const root = view.render(ctx);
  await settle();
  const rowDelete = walk(root, (n) => isButton(n) && textOf(n) === "Delete")[0];
  if (!rowDelete) return { ctx, body: null };
  rowDelete.click();
  await settle();
  return { ctx, body: ctx.modal };
}

for (const [shape, maps] of Object.entries(SHAPES)) {
  const probe = await openDialog(maps, []);
  if (!probe.body) { check(`${shape}: the dialog opens from the Library`, false, "no dialog"); continue; }
  const labels = walk(probe.body, isButton).map(textOf).filter((t) => t !== "Cancel");
  check(`${shape}: the dialog has a button that deletes`, labels.length > 0, labels);
  for (const label of labels) {
    const at = `${shape}, ${label}`;
    const log = [];
    const { ctx, body } = await openDialog(maps, log);
    const buttons = walk(body, isButton);
    const deletes = buttons.filter((b) => textOf(b) !== "Cancel");
    const cancel = buttons.find((b) => textOf(b) === "Cancel");
    const sent = () => log.filter((e) => e[0] === "delete" || e[0] === "migrate").length;
    deletes.find((b) => textOf(b) === label).click();
    await settle();
    check(`${at}: the press sends one call`, sent() === 1, log);
    check(`${at}: while it runs every button that deletes is off`, deletes.every((b) => b.disabled),
          deletes.map((b) => [textOf(b), b.disabled]));
    check(`${at}: Cancel stays on`, cancel && !cancel.disabled, cancel && cancel.disabled);
    for (const b of deletes) b.click();
    await settle();
    check(`${at}: a second press of any of them sends nothing`, sent() === 1, log);
    // The server refuses: the dialog stays, and every one is on again.
    (ctx.pending.shift() || held()).answer.no(new Error("No calibration backup could be made"));
    await settle();
    check(`${at}: refused, the dialog stays open`, !log.some((e) => e[0] === "close"), log);
    check(`${at}: refused, every button that deletes is on again`, deletes.every((b) => !b.disabled),
          deletes.map((b) => [textOf(b), b.disabled]));
    deletes.find((b) => textOf(b) === label).click();
    await settle();
    check(`${at}: pressed again, one more call`, sent() === 2, log);
    (ctx.pending.shift() || held()).answer.ok({ ok: true, migrated: {}, skipped: {} });
    await settle();
    check(`${at}: done, the dialog closes`, log.some((e) => e[0] === "close"), log);
  }
}

console.log(JSON.stringify(results));
