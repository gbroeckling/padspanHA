// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Guests → Lend to a guest (views/guests.js _lendModal): a new stay starts with the "Send notices to" of the last one,
// while that is still offered. RUN: the page drawn from a guests_get answer, its buttons pressed, what it sends read.
//
// usage: guest_lend.mjs <www/padspan-ha dir>; prints one JSON line.

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

install(globalThis);
const G = await import(pathToFileURL(join(process.argv[2], "views", "guests.js")).href);
const wait = () => new Promise(r => globalThis._realSetTimeout(r, 5));
const el = (tag, attrs = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(kids) ? kids : [kids]) if (c != null) n.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
  return n;
};

const PIXEL = "notify.mobile_app_pixel", OTHER = "notify.mobile_app_other";
const stay = (id, start, target, ended = null) => ({ id, pid: `ps_${id}`, name: `Guest ${id}`, tag: `Tag ${id}`, start, ended,
  opts: { notify_arrive: true, notify_leave: true, notify_target: target, off_limits: [], quiet: "", counts_home: false }, summary: {} });

/** The page with these stays; press a button, read the dialog's target, save it. services: what the list offers now
 *  (loaded: the page had it already; else it comes after the dialog has opened). */
async function lend({ sessions = [], services = [PIXEL, OTHER], loaded = true, never = false, press = "Lend to a guest", pick, name = "Sam" }) {
  const data = { enabled: true, tags: [{ pid: "ps_free", label: "Spare", session: null }], sessions, candidates: [] };
  const before = JSON.stringify(data), sent = [];
  let body = null;
  const state = { view: "guests", model: { areas: [] }, _guests: { data, ts: Date.now() }, ...(loaded ? { _notifyServices: services } : {}) };
  const root = G.render({ state, hass: { user: { is_admin: true } }, toast() {}, helpers: { el, errorText: String },
    actions: { renderRooms() {}, openModal: (_t, b) => { body = b; }, closeModal() {}, wsCall: () => (never ? new Promise(() => {}) : Promise.resolve({ services })),
      callWS: async (m) => { sent.push(m); return m.type === "padspan_ha/guests_get" ? JSON.parse(before) : {}; } } });
  const button = (n, words) => n._all().find(b => b.localName === "button" && b.textContent === words);
  button(root, press).click();
  await wait();
  const select = body._all().find(n => n.localName === "select");
  // A browser's <select>: a value that is none of its options leaves it on nothing, and reads "".
  const is = (v) => (select.children.some(c => c.getAttribute("value") === v) ? v : "");
  select.value = is(select.value);
  const opened = { target: select.value, offered: select.children.map(o => o.getAttribute("value")) };
  const untouched = JSON.stringify(data) === before && sent.length === 0;
  if (pick !== undefined) select.value = pick;
  const who = body._all().find(n => n.localName === "input" && n.type === "text");
  if (!who.value) who.value = name;
  (button(body, "Start the stay") || button(body, "Save")).click();
  await wait();
  const saves = sent.filter(m => m.type !== "padspan_ha/guests_get").map(m => ({ type: m.type, session: m.session || null, target: m.notify_target }));
  return { ...opened, untouched, saves, stays: JSON.stringify(data.sessions) === JSON.stringify(sessions) };
}

const ended = stay("a", 100, OTHER, 200), running = stay("b", 300, PIXEL);
const out = {
  // The newest by its start, running or ended, in whatever order they come.
  running: await lend({ sessions: [ended, running] }),
  ended: await lend({ sessions: [stay("a", 100, OTHER), stay("b", 300, PIXEL, 400)] }),
  later: await lend({ sessions: [running], loaded: false }),
  lastWasHa: await lend({ sessions: [stay("b", 300, ""), ended] }),
  gone: await lend({ sessions: [running], services: [OTHER] }),
  none: await lend({ sessions: [] }),
  picked: await lend({ sessions: [running], pick: OTHER }),
  // A stay that is running keeps its own, whatever a newer one uses.
  change: await lend({ sessions: [stay("a", 100, OTHER), stay("b", 300, PIXEL, 400)], press: "Change" }),
  // Its phone not in the list just now, or the list not here yet (or never): saving keeps it, and another can be picked.
  changeGone: await lend({ sessions: [stay("a", 100, OTHER)], services: [PIXEL], press: "Change" }),
  changeGoneLater: await lend({ sessions: [stay("a", 100, OTHER)], services: [PIXEL], loaded: false, press: "Change" }),
  changeNoList: await lend({ sessions: [stay("a", 100, OTHER)], loaded: false, never: true, press: "Change" }),
  changePicked: await lend({ sessions: [stay("a", 100, OTHER)], services: [PIXEL], press: "Change", pick: PIXEL }),
  changeToHa: await lend({ sessions: [stay("a", 100, OTHER)], press: "Change", pick: "" }),
  changeHa: await lend({ sessions: [stay("a", 100, "")], press: "Change" }),
};
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
