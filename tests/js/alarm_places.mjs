// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The owner's three choices about where alarms go (2026-12-27), as the pages show them (views/alert_recipients.js):
// Settings' "Where alarms go" while PadSpan's alerts failed to load, and its Save now while the house waits. RUN: drawn with a fake Home Assistant, as
// tests/js/follow_address.mjs draws its forms.
//
// usage: alarm_places.mjs <www/padspan-ha dir>; prints one JSON line.

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

install(globalThis);
const view = (name) => import(pathToFileURL(join(process.argv[2], "views", name)).href);
const REC = await view("alert_recipients.js");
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

const ME = "jordan@example.com";
const SERVICES = { services: ["notify.mobile_app_pixel", "notify.pushover", "notify.smtp_home"], suggested: "notify.pushover",
  waiting: [], mail_targets: ["notify.smtp_home"] };
const lines = (box) => box._all().filter(n => n.localName === "div" && !n._all().some(x => x.localName === "div" || x.localName === "select"))
  .map(n => n.textContent).filter(Boolean);
const buttons = (box) => box._all().filter(n => n.localName === "button").map(n => n.textContent);

// Settings' "Where alarms go" drawn from what came with the settings; `after`: the notices the server gives when asked
// again (a change made while the alerts failed to load is read back from the server).
async function settings(notices, { admin = true, after = null } = {}) {
  const saves = [], asked = [];
  const ctx = { state: {}, isAdmin: admin, errorText: (e) => e.message,
    ws: async (m) => { asked.push(m); return { ...SERVICES, notices: after || notices }; } };
  let box = REC.noticePlaces(el, ctx, { _notices: notices }, async (patch) => { saves.push(patch); return {}; });
  await wait();
  const drawn = { lines: lines(box), buttons: buttons(box), asked: asked.length };
  const click = async (word) => { box._all().find(n => n.localName === "button" && n.textContent === word)?.click(); await wait(); };
  await click("Remove");
  return { ...drawn, saved: saves, askedAfter: asked.map(m => m.type), after: lines(box) };
}

const out = {};
const FAILED = { follow: null, failed: true, waiting: [["loading", ""]], labels: { "notify.mobile_app_pixel": "Pixel 7" } };
out.failed = {
  places: await settings({ ...FAILED, fallback: [["notify.pushover", ""]], added: [["notify.mobile_app_pixel", ""], ["", ME]],
                           backup: [["notify.pushover", ""], ["notify.mobile_app_pixel", ""], ["", ME]] },
                         { after: { ...FAILED, fallback: [], added: [["notify.mobile_app_pixel", ""], ["", ME]],
                                    backup: [["notify.mobile_app_pixel", ""], ["", ME]] } }),
  none: await settings({ ...FAILED, fallback: [], added: [], backup: [] }),
  notSaved: await settings({ ...FAILED, fallback: null, added: [["notify.pushover", ""]], backup: [["notify.pushover", ""]] }),
  // The server could not say (the settings not loaded either): still being read, as before.
  unknown: await settings({ ...FAILED, fallback: null, added: [], backup: null }),
  member: await settings({ ...FAILED, fallback: [], added: [], backup: [] }, { admin: false }),
};
// Save now while the house waits: the first press asks what would be saved and shows it by name; the second sends back
// what was shown. answers: what the server gives to each ask, in turn.
async function saveNow(notices, answers, { admin = true } = {}) {
  const asked = [];
  const ctx = { state: {}, isAdmin: admin, errorText: (e) => e.message,
    ws: async (m) => { asked.push(m); if (m.type !== "padspan_ha/alert_places_save_now") return { ...SERVICES, notices };
                       const a = answers.shift(); if (a instanceof Error) throw a; return a; } };
  const box = REC.noticePlaces(el, ctx, { _notices: notices }, async () => ({}));
  await wait();
  const steps = [{ lines: lines(box), buttons: buttons(box) }];
  for (const word of ["Save now", "Save these places", "Save these places"]) {
    const b = box._all().find(n => n.localName === "button" && n.textContent === word);
    if (!b) break;
    b.click();
    await wait();
    steps.push({ pressed: word, lines: lines(box), buttons: buttons(box),
                 status: box._all().filter(n => n.localName === "span").map(n => n.textContent).join("") });
  }
  return { steps, asked: asked.filter(m => m.type === "padspan_ha/alert_places_save_now") };
}
const WAITING = { follow: [], fallback: null, added: [], failed: false, can_save_now: true,
                  waiting: [["integration", "Google Mail"]], labels: { "notify.mobile_app_pixel": "Pixel 7" } };
const PREVIEW = { alarms: [["notify.smtp_home", ""], ["", ME]], fallback: [["notify.smtp_home", ""]],
                  alerts: [{ name: "Keys", places: [["", ME]], alarms: [["notify.smtp_home", ""]] },
                           { name: "Wallet", places: [], alarms: [] }],
                  waiting: [["integration", "Google Mail"]], labels: { "notify.mobile_app_pixel": "Pixel 7" }, seen: "abc" };
const SAVED = { follow: [["", ME]], fallback: [["notify.smtp_home", ""]], added: [], failed: false, can_save_now: false, waiting: [] };
out.saveNow = {
  saved: await saveNow(WAITING, [{ saved: false, preview: PREVIEW }, { saved: true, notices: SAVED }]),
  changed: await saveNow(WAITING, [{ saved: false, preview: PREVIEW },
                                   { saved: false, changed: true, preview: { ...PREVIEW, alarms: [], fallback: [], seen: "def",
                                     alerts: [{ name: "Keys", places: [], alarms: [] }] } },
                                   { saved: true, notices: SAVED }]),
  refused: await saveNow(WAITING, [new Error("PadSpan hasn't finished loading.")]),
  notOffered: await saveNow({ ...WAITING, can_save_now: false }, []),
  saved_house: await saveNow({ ...SAVED }, []),
  member: await saveNow(WAITING, [], { admin: false }),
};
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
