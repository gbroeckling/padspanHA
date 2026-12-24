// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Cleanup card (views/cleanup_card.js), RUN against a fake connection: closed until asked; the list; a point's
// change through its preview and confirm (worse said so, a hand-placed point asked twice, No sends nothing); a
// receiver moved, its readings set aside, placed right; an Undo; German.
//
// usage: cleanup_card.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: cleanup_card.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};
const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const CU = await import(pathToFileURL(join(WWW, "views", "cleanup_card.js")).href);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, out = []) => { for (const c of n.children || []) { out.push(c); all(c, out); } return out; };
const byKey = (node, key) => all(node).find(b => b.getAttribute && b.getAttribute("data-cleanup") === key);
const keyed = (node, key) => all(node).filter(b => b.getAttribute && b.getAttribute("data-cleanup") === key);
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); for (let i = 0; i < 4; i++) await tick(); };

const LIST = {
  radios: [{ source: "aa:01", name: "Hall plug", kind: "misplaced", strong: true, agree: ["changed", "fits"], explains: 3,
    placed: { x_m: 2, y_m: 2, floor_id: "main" }, found: { x_m: 6, y_m: 5, floor_id: "main", room: "Hall" }, since: null },
  { source: "aa:02", name: "Office proxy", kind: "changed", strong: true, agree: ["changed"], explains: 0,
    placed: { x_m: 1, y_m: 7, floor_id: "main" }, found: null, since: { after: "2026-11-05T00:00:00+00:00", before: "2026-11-20T00:00:00+00:00" } }],
  points: [{ id: "cp_1", ids: ["cp_1", "cp_2"], label: "By the door", room: "Kitchen", floor_id: "main", x_m: 1.5, y_m: 1.5, collected_at: "2026-10-01T10:00:00+00:00",
    sender: "owner", weight: 1, strikes: 5, away_m: 6.2, other_floor: false, spots: [], to: { x_m: 8, y_m: 6, floor_id: "main" } }],
  spots: { runs: 20, pauses: 10, points: 60 }, ts: 1, undo: [{ id: "cu_1", at: 1796000000, kind: "point", action: "delete", label: "Old one", done: false }],
};
const PREVIEW = { action: "delete", point: { id: "cp_1", label: "By the door", weight: 1, x_m: 1.5, y_m: 1.5 }, to: null, weight_to: null,
  owner: true, checked: 12, n: 1, live: { n: 190, spots: 208, before: 105, after: 113, worse: false }, before: { right: 7, median_m: 2.1 }, after: { right: 10, median_m: 1.2 }, worse: false };

function host(over = {}) {
  const sent = [], asked = [], toasts = [];
  let yes = true;
  const h = {
    sent, asked, toasts, setYes: (v) => { yes = v; },
    callWS: async (m) => {
      sent.push(m);
      const ty = m.type.replace("padspan_ha/", "");
      if (over[ty]) return typeof over[ty] === "function" ? over[ty](m) : over[ty];
      if (ty === "cleanup_get") return JSON.parse(JSON.stringify(LIST));
      if (ty === "cleanup_preview" && m.source) return { source: m.source, to: {}, live: { n: 190, before: 105, after: 96, worse: true }, worse: true };
      if (ty === "cleanup_preview") return { ...JSON.parse(JSON.stringify(PREVIEW)), action: m.action };
      return { done: "x", undo: "cu_9" };
    },
    toast: (t, bad) => toasts.push([t, !!bad]),
    ask: async (q, y) => { asked.push([q, y]); return yes; },
  };
  return h;
}
const types = (h) => h.sent.map(m => m.type.replace("padspan_ha/", ""));

// Closed until asked: nothing worked out, nothing read.
{
  const h = host();
  const c = CU.createCleanupCard(h);
  check("closed", c.node.textContent.includes("Cleanup") && byKey(c.node, "open") && h.sent.length === 0, c.node.textContent);
  await press(byKey(c.node, "open"));
  const txt = c.node.textContent;
  check("list", types(h).join() === "cleanup_get" && txt.includes("Hall plug") && txt.includes("its signal fits better 5 m from where the map has it") && txt.includes("a guess from signal strength, not where it is")
    && txt.includes("One is listed only when two of three checks agree, or one is very strong.")
    && txt.includes("Found by: a change since calibration, where its signal fits.") && txt.includes("Found by: a change since calibration. One check alone, and a very strong one.") && txt.includes("2 points from this spot") && txt.includes("It explains 3 strikes against your points.")
    && txt.includes("Office proxy") && txt.includes("Seems moved, swapped or re-powered between") && txt.includes("By the door")
    && txt.includes("matched it better than the points where they stood, 5 times") && txt.includes("placed by you")
    && byKey(c.node, "undo-cu_1"), txt);
  // A point deleted: the preview first, the confirm says what and how it goes; a hand-placed point asked twice.
  await press(keyed(c.node, "delete")[0]);
  check("point", types(h).slice(-1)[0] === "cleanup_preview" && h.sent.slice(-1)[0].action === "delete" && h.sent.slice(-1)[0].point === "cp_1", h.sent);
  const conf = byKey(c.node, "confirm");
  check("point", conf && conf.textContent.includes("This point is deleted from calibration.")
    && conf.textContent.includes("Live positions: 105 of 190 test spots in the right room now, 113 with this change.")
    && conf.textContent.includes("Fingerprints: of the robovac's 12 readings near it, 7 are matched within 1.5 m now, and 10 with this change.")
    && conf.textContent.includes("You placed this point by hand.") && !conf.textContent.includes("worse"), conf && conf.textContent);
  h.setYes(false);
  await press(byKey(c.node, "apply"));
  check("point", !types(h).includes("cleanup_act") && h.asked.length === 1, "No to the second question: nothing sent");
  h.setYes(true);
  await press(byKey(c.node, "apply"));
  const act = h.sent.filter(m => m.type === "padspan_ha/cleanup_act");
  check("point", act.length === 1 && act[0].action === "delete" && act[0].point === "cp_1" && types(h).slice(-1)[0] === "cleanup_get", h.sent);
  // Keep it: no preview, no question.
  await press(keyed(c.node, "keep")[0]);
  check("point", h.sent.filter(m => m.type === "padspan_ha/cleanup_act").slice(-1)[0].action === "keep", h.sent);
  // Undo.
  await press(byKey(byKey(c.node, "undo-cu_1"), "undo"));
  check("undo", h.sent.some(m => m.type === "padspan_ha/cleanup_undo" && m.undo === "cu_1"), h.sent);
}
// Worse said so; Cancel sends nothing.
{
  const h = host({ cleanup_preview: { ...PREVIEW, action: "less", owner: false, weight_to: 0.5, before: { right: 9 }, after: { right: 6 }, worse: true } });
  const c = CU.createCleanupCard(h);
  await press(byKey(c.node, "open"));
  await press(keyed(c.node, "less")[0]);
  const conf = byKey(c.node, "confirm");
  check("worse", conf && conf.textContent.includes("This change makes PadSpan's positions worse.")
    && conf.textContent.includes("Its weight goes from 1 to 0.5") && !conf.textContent.includes("by hand"), conf && conf.textContent);
  await press(byKey(c.node, "cancel"));
  check("worse", !byKey(c.node, "confirm") && !types(h).includes("cleanup_act"), types(h));
}
// A receiver: moved (asked), its readings set aside (asked), placed right; Show me.
{
  const h = host();
  const c = CU.createCleanupCard(h);
  await press(byKey(c.node, "open"));
  await press(byKey(c.node, "radio-show"));
  check("radio", all(c.node).some(n => n.localName === "svg" || String(n.innerHTML || "").includes("<svg")), "the map");
  // What may be answered: it's right, show me, what changed, it is there. Right first; leaving a receiver out never.
  const rows = all(c.node).filter(n => n.getAttribute && /^radio-(right|show|aside|move)$/.test(n.getAttribute("data-cleanup") || "")).map(n => n.getAttribute("data-cleanup"));
  check("radio", rows.join() === "radio-right,radio-show,radio-move,radio-right,radio-aside", rows);
  check("radio", !/leave (it|this receiver) out|switch (it|this receiver) off|exclude|disable|put it in|really is at/i.test(c.node.textContent), c.node.textContent);
  // Moving it asks whether it really is there, with what it does to live positions, then its own Move it.
  await press(byKey(c.node, "radio-move"));
  const conf = byKey(c.node, "confirm");
  check("radio", conf && conf.textContent.includes("Does Hall plug really hang there? Move it only if you know it does"), conf && conf.textContent);
  check("radio", conf && conf.textContent.includes("105 of 190 test spots in the right room now, 96 with this change") && conf.textContent.includes("positions worse")
    && !types(h).includes("cleanup_radio_act"), conf && conf.textContent);
  await press(byKey(c.node, "apply"));
  await press(byKey(c.node, "radio-aside"));
  await press(keyed(c.node, "radio-right")[0]);
  const acts = h.sent.filter(m => m.type === "padspan_ha/cleanup_radio_act").map(m => `${m.source}:${m.action}`);
  check("radio", acts.join() === "aa:01:move,aa:02:aside,aa:01:right" && h.asked.length === 1, acts);
  await press(byKey(c.node, "radio-move"));
  await press(byKey(c.node, "cancel"));
  check("radio", h.sent.filter(m => m.type === "padspan_ha/cleanup_radio_act").length === 3, "No: nothing sent");
}
// A LiDAR walk (the iPhone app's): listed with its rooms and points, removed whole through the point's preview and
// confirm, never asked twice (no point of it was placed by hand), its Undo said as a walk; a suspected point from a walk
// says so.
{
  const WALKS = [{ id: "lw_1", kind: "lidar_walk", ids: ["cp_w1", "cp_w2"], n: 7, rooms: ["Kitchen", "Hall"], floor_id: "main", x_m: 4, y_m: 3,
    collected_at: "2026-12-23T10:00:00+00:00", label: "Kitchen, Hall", sender: "lidar" }];
  const h = host({ cleanup_get: () => ({ ...JSON.parse(JSON.stringify(LIST)), points: [{ ...LIST.points[0], sender: "lidar" }], walks: WALKS,
    undo: [{ id: "cu_7", at: 1796000000, kind: "point", action: "delete", label: "Kitchen, Hall", walk: true, done: false }] }),
    cleanup_preview: (m) => ({ ...JSON.parse(JSON.stringify(PREVIEW)), action: m.action, owner: false, n: 7, checked: 0 }) });
  const c = CU.createCleanupCard(h);
  await press(byKey(c.node, "open"));
  const txt = c.node.textContent;
  check("walk", txt.includes("LiDAR walks") && txt.includes("Points from the PadSpan app's walks, each where the phone was.")
    && txt.includes("Kitchen, Hall") && txt.includes("7 points") && txt.includes("from a LiDAR walk")
    && txt.includes("LiDAR walk: Kitchen, Hall · deleted") && byKey(c.node, "walk-lw_1"), txt);
  await press(byKey(c.node, "walk-delete"));
  const last = h.sent.slice(-1)[0];
  check("walk", last.type === "padspan_ha/cleanup_preview" && last.point === "lw_1" && last.action === "delete", h.sent);
  const conf = byKey(c.node, "confirm");
  check("walk", conf && conf.textContent.includes("These 7 points are deleted from calibration.") && !conf.textContent.includes("by hand")
    && conf.textContent.includes("Calibration is backed up first, and you can undo it below."), conf && conf.textContent);
  await press(byKey(c.node, "apply"));
  const act = h.sent.filter(m => m.type === "padspan_ha/cleanup_act");
  check("walk", act.length === 1 && act[0].point === "lw_1" && act[0].action === "delete" && h.asked.length === 0, h.sent);
}
// In German.
{
  const lang = await I.useLanguage({ language: "de" }, ["robot2"]);
  const h = host();
  const c = CU.createCleanupCard(h);
  check("german", lang === "de" && c.node.textContent.includes("Aufräumen") && byKey(c.node, "open").textContent === "Verdächtige Punkte prüfen", c.node.textContent);
  await press(byKey(c.node, "open"));
  const de = c.node.textContent;
  check("german", de.includes("Empfänger") && de.includes("Verdächtige Punkte") && de.includes("von dir gesetzt") && keyed(c.node, "keep")[0].textContent === "Behalten"
    && !de.includes("Suspected bad points"), de);
  await I.useLanguage({ language: "en" }, ["robot2"]);
}
console.log(JSON.stringify({ cases, failures }));
