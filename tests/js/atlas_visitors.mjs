// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The visitors list on the Atlas (views/atlas_visitors.js), RUN with a scripted
// guests_here: nothing while no one is visiting or Guests is off, each visitor
// by name with their room ("in the house" while not placed yet), read again
// every POLL_S and never while the page is hidden, a failed read keeping the
// list until three in a row, the lower left corner kept clear of the foot,
// pinned to the panel's corner, scaled on a wall, one element across renders,
// the reads stopping when it is off, and its words in German.
//
// usage: atlas_visitors.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install, timerQueue } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: atlas_visitors.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { check(name, false, String(e && e.stack || e)); } };

globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const AV = await import(pathToFileURL(join(WWW, "views", "atlas_visitors.js")).href);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 4; i++) await tick(); };
const all = (n, out = []) => { for (const c of n.children || []) { out.push(c); all(c, out); } return out; };
const rows = (el) => all(el).filter(n => n.getAttribute && n.getAttribute("data-visitor") !== null && n.getAttribute("data-visitor") !== undefined);
const said = (el) => rows(el).map(r => r.children.map(c => c.textContent).join(" · "));
const pending = () => timerQueue.filter(Boolean);
const fire = async () => { const t = pending()[0]; timerQueue.length = 0; if (t) await t.fn(); await settle(); };
const reset = () => { timerQueue.length = 0; document.hidden = false; };

const HERE = { enabled: true, here: [{ name: "Jennie", room: null }, { name: "Zoe", room: "Kitchen" }] };
function make(answers = [HERE]) {
  const log = { reads: 0 };
  const card = AV.createVisitorsCard({
    read: async () => { const a = answers[Math.min(log.reads, answers.length - 1)]; log.reads += 1; if (a instanceof Error) throw a; return JSON.parse(JSON.stringify(a)); },
  });
  return { card, log };
}

await tryCase("off", async () => {
  reset();
  const m = make();
  const el = m.card.node({ on: false });
  await settle();
  check("off: not on a display screen: nothing, never read", el === null && m.log.reads === 0 && pending().length === 0, { el, reads: m.log.reads });
});

await tryCase("list", async () => {
  reset();
  const m = make();
  const el = m.card.node({ on: true });
  await settle();
  check("list: each visitor by name with their room, in the house while not placed yet",
    JSON.stringify(said(el)) === JSON.stringify(["Jennie · in the house", "Zoe · Kitchen"]) && el.style.display !== "none"
    && all(el).some(n => n.textContent === "Visitors"), said(el));
  check("list: in the lower left corner", el.style.position === "absolute" && el.style.left === "12px" && el.style.bottom === "12px", el.style.cssText);
  check("list: one element across renders", m.card.node({ on: true }) === el);
  check("list: read again every POLL_S", pending().length === 1 && pending()[0].ms === AV.POLL_S * 1000, pending().map(t => t.ms));
  m.card.stop();
});

await tryCase("empty", async () => {
  reset();
  for (const [what, got] of [["nobody visiting", { enabled: true, here: [] }], ["Guests off", { enabled: false, here: [] }],
                             ["an answer it can't read", { nope: 1 }]]) {
    const m = make([got]);
    const el = m.card.node({ on: true });
    await settle();
    check(`empty: ${what}: nothing drawn`, el.style.display === "none" && !rows(el).length, el.style.cssText);
    m.card.stop();
    reset();
  }
});

await tryCase("poll", async () => {
  reset();
  const gone = { enabled: true, here: [{ name: "Zoe", room: "Den" }] };
  const m = make([HERE, gone, { enabled: true, here: [] }]);
  const el = m.card.node({ on: true });
  await settle();
  await fire();
  check("poll: a visitor who left goes, one who moved shows the new room", JSON.stringify(said(el)) === JSON.stringify(["Zoe · Den"]), said(el));
  await fire();
  check("poll: the last one gone: nothing drawn", el.style.display === "none", el.style.cssText);
  // The page hidden: not read, looked at again later.
  document.hidden = true;
  const before = m.log.reads;
  await fire();
  check("poll: never read while the page is hidden", m.log.reads === before && pending().length === 1, m.log.reads);
  document.hidden = false;
  m.card.node({ on: false });
  check("poll: off: the reads stop and nothing shows", pending().length === 0 && el.style.display === "none", pending().length);
  m.card.stop();
});

await tryCase("again", async () => {
  reset();
  const m = make([HERE, { enabled: true, here: [{ name: "Zoe", room: "Den" }] }]);
  const el = m.card.node({ on: true });
  await settle();
  m.card.stop();
  const back = m.card.node({ on: true });              // Guests on again, hours later: before its first read lands
  const before = back.style.display === "none";
  await settle();
  check("again: on again after it was stopped, the old visitors never show; the new read does",
    before && JSON.stringify(said(back)) === JSON.stringify(["Zoe · Den"]), { before, now: said(back) });
  m.card.stop();
});

await tryCase("fails", async () => {
  reset();
  const m = make([HERE, new Error("x"), new Error("x"), new Error("x")]);
  const el = m.card.node({ on: true });
  await settle();
  await fire(); await fire();
  const kept = rows(el).length === 2;
  await fire();
  check("fails: a failed read keeps the list, three in a row hide it", kept && el.style.display === "none", { kept });
  m.card.stop();
});

await tryCase("place", async () => {
  reset();
  const m = make();
  let foot = 30;
  const el = m.card.node({ on: true, foot: () => foot });
  await settle();
  check("place: above the foot (a wall's scene row, Live Aboard's bar)", el.style.bottom === "42px", el.style.bottom);
  m.card.node({ on: true, pin: () => true, foot: 0 });
  check("place: pinned to the panel's bottom left while the map's foot is below the screen",
    el.style.position === "fixed" && el.style.left === "var(--lv-pin-l,12px)", el.style.cssText);
  m.card.node({ on: true, wall: true });
  check("place: scaled up on a wall", String(el.style.zoom || el.style.cssText).includes("--wall"), el.style.cssText);
  m.card.node({ on: true, left: () => 44 });
  check("place: past the map's rail", el.style.left === "56px", el.style.left);
  m.card.stop();
});

await tryCase("german", async () => {
  reset();
  await I.useLanguage({ language: "de" }, ["panel"]);
  const m = make();
  const el = m.card.node({ on: true });
  await settle();
  check("german: its words in German", all(el).some(n => n.textContent === "Besucher") && said(el).includes("Jennie · im Haus"), said(el));
  m.card.stop();
  await I.useLanguage({ language: "en" }, ["panel"]);
});

console.log(JSON.stringify({ cases, failures }));
