// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// What an alert's form says of the address typed in it: where alerts really go, and where the Test went. RUN: Follow
// (Basic and Advanced) and Manage → Events, drawn with a fake Home Assistant that answers as ws_notify.py does.
//
// usage: follow_address.mjs <www/padspan-ha dir>; prints one JSON line.

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

install(globalThis);
const view = (name) => import(pathToFileURL(join(process.argv[2], "views", name)).href);
const FOLLOW = await view("follow.js"), MANAGE = await view("manage.js");
const wait = () => new Promise(r => globalThis._realSetTimeout(r, 10));
const el = (tag, attrs = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "style") n.style.cssText = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(kids) ? kids : [kids]) if (c != null) n.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
  return n;
};
const any = () => new Proxy(() => el("span"), { get: (_t, k) => (k === "then" ? undefined : any()) });
const orAny = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : any()) });

const ME = "jordan@example.com";
const THERE = { service: "smtp_home", to_address: true, also: "" }, ELSEWHERE = { service: "pushover", to_address: false, also: "" };

async function form(which, cfg, goes, { type = null, choose = null } = {}) {
  const asked = [];
  const tag = { key: "ble:x", address: "AA:00", user_label: "Keys", room: "Hall", kind: "ble" };
  const state = { dataMode: "live", complexity: which === "follow-basic" ? "basic" : "advanced", followedAddrs: new Set(), settings: {},
    model: { areas: [], floors: [] }, live: { snapshot: { objects: { list: [tag] }, ble: { radios: [], advertisements: [] } } },
    followAddr: "ble:x", manageTab: "events", _notifyServices: ["notify.mobile_app_pixel"],
    followAlertConfig: { "ble:x": { ...cfg }, "AA:00": { ...cfg } } };
  const wsCall = async (cmd, d) => {
    if (cmd === "padspan_ha/notify_test") return { ok: true, service: goes.service, to_address: goes.to_address, also: goes.also, nobody: !!goes.nobody };
    if (cmd !== "padspan_ha/notify_services_list") return {};
    if (d && d.email) asked.push(d.email);
    return { services: ["notify.mobile_app_pixel"], ...(d && d.email ? { goes_to: goes } : {}) };
  };
  const ctx = orAny({ state, toast() {}, hass: { states: {}, user: { is_admin: true } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button"), errorText: String }),
    actions: orAny({ wsCall, renderRooms() {}, objectLabelList: async () => ({}), followAlertGet: async () => ({}), followAlertsGet: async () => ({}) }) });
  const root = (which === "manage" ? MANAGE : FOLLOW).render(ctx);
  await wait();
  const all = root._all();
  const email = all.find(n => n.localName === "input" && n.getAttribute("type") === "email");
  const select = all.find(n => n.localName === "select" && n.children.some(o => o.textContent === "Auto-detect"));
  const line = all.find(n => n.getAttribute && n.getAttribute("data-goes-to") !== null);
  email.value = cfg.email || "";
  if (type !== null) {
    email.value = type;
    for (const ev of ["input", "change"]) email.dispatchEvent({ type: ev, target: email });
    await wait();
  }
  if (choose) { select.value = choose; select.dispatchEvent({ type: "change", target: select }); await wait(); }
  const shown = line.style.display === "none" ? "" : line.textContent;
  all.find(n => n.localName === "button" && (n.textContent === "Send Test" || n.textContent === "Test Notification")).click();
  await wait();
  const test = root._all().map(n => (n.localName === "span" ? n.textContent : "")).find(x => x.startsWith("Test sent") || x.startsWith("Nobody got") || x.startsWith("Enter a")) || "";
  return { line: shown, asked: asked.length, test };
}

const out = {};
for (const which of ["follow-basic", "follow-advanced", "manage"]) {
  out[which] = {
    there: await form(which, { email: ME }, THERE),
    also: await form(which, { email: ME }, { ...THERE, also: "pushover" }),
    elsewhere: await form(which, { email: ME }, ELSEWHERE),
    away: await form(which, { email: ME }, { service: "notify.mail_alex", to_address: false, also: "", nobody: true }),
    nowhere: await form(which, { email: ME }, { service: "", to_address: false }),
    "no address": await form(which, {}, THERE),
    "half an address": await form(which, { email: "jordan@" }, THERE),
    "a service chosen": await form(which, { email: ME, notify_service: "notify.mobile_app_pixel" }, { service: "mobile_app_pixel", to_address: false }),
    typed: await form(which, {}, THERE, { type: ME }),
    "then chosen": await form(which, { email: ME }, THERE, { choose: "notify.mobile_app_pixel" }),
  };
}
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
