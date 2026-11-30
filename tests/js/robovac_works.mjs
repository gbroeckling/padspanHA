// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Mapping block's robot picker (views/robovac_works.js pickPart), RUN
// against a fake panel context and the contract's fixture statuses
// (tests/fixtures/robot/status_*.json): nothing is read until asked, Home
// Assistant's robots best first with how far PadSpan goes with each, a pick
// sending vacuum_robot_set {entity} only, the robot picked shown (another is
// picked with the card's Change), a robot reached by its address, a refusal
// in words, the robot's card opened from here, and German.
//
// usage: robovac_works.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_works.mjs <www/padspan-ha dir>"); process.exit(2); }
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
const W = await import(pathToFileURL(join(WWW, "views", "robovac_works.js")).href);
const RC = await import(pathToFileURL(join(WWW, "views", "robovac_card.js")).href);
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const ticks = async (n = 6) => { for (let i = 0; i < n; i++) await tick(); };
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await tick(); await tick(); };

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

/** A Mapping-tab context: wsCall answers from `answers` (type → status or function), records every call. */
function makeCtx(answers) {
  const sent = [], toasts = [];
  let renders = 0;
  const ctx = {
    sent, toasts, get renders() { return renders; },
    hass: { user: { is_admin: true }, callWS: async (msg) => { sent.push(msg); return FIX("status_dreame"); } },
    state: { _vacuumImport: { open: true }, kioskMode: false },
    helpers: { el, errorText: (e) => `error: ${e && e.message}` },
    toast: (m, bad) => toasts.push([m, !!bad]),
    actions: {
      renderRooms: () => { renders += 1; },
      wsCall: async (type, data) => {
        sent.push({ type, ...(data || {}) });
        const a = answers[type.replace("padspan_ha/", "")];
        return typeof a === "function" ? a(data || {}) : a;
      },
    },
  };
  return ctx;
}
const draw = (ctx) => { const box = el("div"); W.pickPart(ctx, box); return box; };
const btn = (box, label) => all(box, "button").find(b => b.textContent === label);

// Opened: the line and its two buttons, nothing read; asked, Home Assistant's robots best first; a pick sends {entity}.
{
  const order = FIX("status_unset");
  const ctx = makeCtx({
    vacuum_robot_status: () => ({ ...order, robots: [...order.robots].reverse() }),
    vacuum_robot_set: () => FIX("status_dreame"),
  });
  let box = draw(ctx);
  check("pick-mapping", box.textContent.includes("Your robot vacuum") && btn(box, "Pick it from Home Assistant") && btn(box, "Open its card"), box.textContent);
  check("pick-mapping", ctx.sent.length === 0, ctx.sent);
  await press(btn(box, "Pick it from Home Assistant"));
  box = ctx.state._robotPick.box;
  check("pick-mapping", ctx.sent.length === 1 && ctx.sent[0].type === "padspan_ha/vacuum_robot_status" && ctx.sent[0].rooms === true, ctx.sent);
  const sel = all(box, "select")[0];
  const opts = sel ? sel.children.map(o => o.textContent) : [];
  check("pick-mapping", opts.join("|") === "Pick the robot in Home Assistant|Roborock S8 · room location runs|MOVA P10 Pro Ultra · room location runs"
    + "|Valetudo robot · map and live place|Roomba · card only" && !btn(box, "Pick it from Home Assistant"), opts);
  sel.value = "vacuum.mova_p10";
  await press(btn(box, "Use this one"));
  const set = ctx.sent.find(m => m.type === "padspan_ha/vacuum_robot_set");
  check("pick-mapping", set && set.entity === "vacuum.mova_p10" && Object.keys(set).join() === "type,entity", set);
  box = ctx.state._robotPick.box;
  // Picked: that robot and its card; another is picked with Change on the card, not here (contract §6.3).
  check("pick-mapping", box.textContent.includes("Through Home Assistant: MOVA P10 Pro Ultra") && box.textContent.includes("room location runs")
    && btn(box, "Open its card") && !btn(box, "Change") && all(box, "select").length === 0, box.textContent);
  // The Rooms card drawn again: the same, from what was read, with nothing read again.
  const n = ctx.sent.length;
  const again = draw(ctx);
  check("pick-mapping", again.textContent.includes("Through Home Assistant: MOVA P10 Pro Ultra") && ctx.sent.length === n, again.textContent);
  // Asked with a robot already picked: that robot, no list.
  const c2 = makeCtx({ vacuum_robot_status: FIX("status_ha_vacuum") });
  const b2 = draw(c2);
  await press(btn(b2, "Pick it from Home Assistant"));
  const t2 = c2.state._robotPick.box.textContent;
  check("pick-mapping", t2.includes("Through Home Assistant: Roomba") && t2.includes("card only") && all(c2.state._robotPick.box, "select").length === 0, t2);
}

// A robot reached by its address: said, nothing to pick. No robot in Home Assistant: said.
{
  const ctx = makeCtx({ vacuum_robot_status: FIX("status_rest") });
  const box = draw(ctx);
  await press(btn(box, "Pick it from Home Assistant"));
  const text = ctx.state._robotPick.box.textContent;
  check("pick-address", text.includes("A robot running Valetudo: its address http://192.168.1.50") && all(ctx.state._robotPick.box, "select").length === 0, text);
  const c2 = makeCtx({ vacuum_robot_status: { ...FIX("status_unset"), robots: [] } });
  const b2 = draw(c2);
  await press(btn(b2, "Pick it from Home Assistant"));
  check("pick-address", c2.state._robotPick.box.textContent.includes("Home Assistant shows no robot vacuum."), c2.state._robotPick.box.textContent);
}

// A refusal: in words (not_vacuum), or the panel's own words for anything else.
{
  const ctx = makeCtx({
    vacuum_robot_status: FIX("status_unset"),
    vacuum_robot_set: () => { throw Object.assign(new Error("nope"), { code: "not_vacuum" }); },
  });
  const box = draw(ctx);
  await press(btn(box, "Pick it from Home Assistant"));
  const b = ctx.state._robotPick.box;
  all(b, "select")[0].value = "vacuum.roomba";
  await press(btn(b, "Use this one"));
  check("pick-refused", ctx.state._robotPick.box.textContent.includes("Pick one of Home Assistant's vacuum entities."), ctx.state._robotPick.box.textContent);
  const c2 = makeCtx({ vacuum_robot_status: () => { throw Object.assign(new Error("boom"), { code: "addon_required" }); } });
  const b2 = draw(c2);
  await press(btn(b2, "Pick it from Home Assistant"));
  check("pick-refused", c2.state._robotPick.box.textContent.includes("error: boom") && btn(c2.state._robotPick.box, "Pick it from Home Assistant"), c2.state._robotPick.box.textContent);
}

// Open its card: the robovac card with the panel's api; its import step comes back to this block.
{
  const ctx = makeCtx({ vacuum_robot_status: FIX("status_mqtt_suggest") });
  ctx.hass.callWS = async (msg) => { ctx.sent.push(msg); return FIX("status_mqtt_suggest"); };
  const box = draw(ctx);
  await press(btn(box, "Open its card"));
  const card = all(document.body, "div").find(d => d.className === "ps-robovac-card");
  check("pick-open-card", card && card.textContent.includes("What works with this robot") && ctx.sent.some(m => m.type === "padspan_ha/vacuum_robot_status"), card && card.textContent);
  ctx.state._vacuumImport.open = false;
  const a = all(card, "a").find(x => x.textContent.startsWith("Import its map from"));
  for (const f of (a._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: a });
  check("pick-open-card", ctx.state._vacuumImport.open === true && ctx.renders === 1 && !all(document.body, "div").some(d => d.className === "ps-robovac-card"), ctx.renders);
  // The card's import step hands the block the robot's map camera to read (2026-11-29: the list stayed blank).
  check("pick-camera", ctx.state._vacuumImport.cam === "camera.valetudo_robot_map_data", ctx.state._vacuumImport.cam);
  RC.closeRobovacCard();
  // The card closed: the robot picked is read again, not offered as "Pick it from Home Assistant" (2026-11-29).
  await ticks(10);
  const after = ctx.state._robotPick.box;
  check("pick-card-closed", after.textContent.includes("Through Home Assistant: Valetudo robot") && !btn(after, "Pick it from Home Assistant"), after.textContent);
}

// Picked here: its map camera goes to the block's camera list, unless one was picked there already.
{
  const ctx = makeCtx({ vacuum_robot_status: FIX("status_unset"), vacuum_robot_set: () => FIX("status_dreame") });
  const box = draw(ctx);
  await press(btn(box, "Pick it from Home Assistant"));
  const b = ctx.state._robotPick.box;
  all(b, "select")[0].value = "vacuum.mova_p10";
  const before = ctx.renders;
  await press(btn(b, "Use this one"));
  check("pick-camera", ctx.state._vacuumImport.cam === "camera.mova_p10_map" && ctx.renders === before + 1, [ctx.state._vacuumImport.cam, ctx.renders]);
  const c2 = makeCtx({ vacuum_robot_status: FIX("status_dreame") });
  c2.state._vacuumImport.cam = "camera.other_map";
  await press(btn(draw(c2), "Pick it from Home Assistant"));
  check("pick-camera", c2.state._vacuumImport.cam === "camera.other_map" && c2.renders === 0, [c2.state._vacuumImport.cam, c2.renders]);
}

// In German.
{
  const lang = await I.useLanguage({ language: "de" }, ["robot"]);
  const ctx = makeCtx({ vacuum_robot_status: FIX("status_unset") });
  const box = draw(ctx);
  check("pick-german", lang === "de" && box.textContent.includes("Dein Saugroboter") && btn(box, "Aus Home Assistant wählen") && btn(box, "Seine Karte öffnen"), box.textContent);
  await press(btn(box, "Aus Home Assistant wählen"));
  const b = ctx.state._robotPick.box;
  check("pick-german", all(b, "option").some(o => o.textContent === "Roomba · nur Status und Tasten") && btn(b, "Diesen nehmen")
    && !b.textContent.includes("Pick the robot"), b.textContent);
  await I.useLanguage({ language: "en" }, ["robot"]);
}

console.log(JSON.stringify({ cases, failures }));
