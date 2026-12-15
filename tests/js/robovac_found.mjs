// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// What the robot found (views/robovac_found.js), RUN with the card's kit and a
// fake backend: nothing drawn while found_on is false; each kind in words with
// every placeholder filled; a door question's answers, Apply for a receiver's
// place, Show me, Ignore and Undo each sending vacuum_found_act; the findings
// read once, not on every redraw; and its words in German.
//
// usage: robovac_found.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_found.mjs <www/padspan-ha dir>"); process.exit(2); }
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
const F = await import(pathToFileURL(join(WWW, "views", "robovac_found.js")).href);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await tick(); };

const FOUND = [
  { id: "f_1", kind: "moved", group: "placement", source: "aa:00:00:00:00:01", name: "Hall plug", confidence: "high",
    placed: { room: "Kitchen" }, found: { room: "Hall", distance_m: 3.2 } },
  { id: "cu_AA", kind: "changed", group: "placement", source: "aa:00:00:00:00:21", name: "Den proxy", confidence: "high", placed: {}, found: {},
    since: { after: "2026-11-05T00:00:00+00:00", before: "2026-11-20T00:00:00+00:00" } },
  { id: "f_2", kind: "other_floor", group: "placement", source: "aa:00:00:00:00:02", confidence: "medium",
    placed: { floor_id: "upper" }, found: { floor_id: "main" } },
  { id: "f_3", kind: "weak", group: "operation", source: "aa:00:00:00:00:03", confidence: "high", evidence: { weaker_db: 15.2, spots: 14 } },
  { id: "f_4", kind: "weak_side", group: "operation", source: "aa:00:00:00:00:04", confidence: "medium",
    evidence: { weaker_db: 13.1, spots: 12, weak_spots: 5, rooms: ["Den"] } },
  { id: "f_5", kind: "silent", group: "operation", source: "aa:00:00:00:00:05", confidence: "high", evidence: { heard: 0, spots: 9 } },
  { id: "f_6", kind: "few_packets", group: "operation", source: "aa:00:00:00:00:06", confidence: "medium", evidence: { per_min: 3, others_per_min: 28 } },
  { id: "f_7", kind: "no_room", group: "mapping", rooms: ["Hall", "Den"], confidence: "high", evidence: { area_m2: 2.5, cleans: 3 } },
  { id: "f_8", kind: "edge_out", group: "mapping", rooms: ["Kitchen"], confidence: "high", evidence: { past_m: 0.3 } },
  { id: "f_9", kind: "cal_label", group: "calibration", label_room: "Den", drawn_room: "Kitchen", points: ["cp_a", "cp_b"], confidence: "high", evidence: { points: 2 } },
  { id: "f_10", kind: "cal_pull", group: "calibration", label: "[auto] Keys", points: ["cp_c"], confidence: "medium", evidence: { points: 1, spots: 3, away_m: 9.5, other_floor: false } },
  { id: "f_11", kind: "opening", group: "doors", rooms: ["Hall", "Kitchen"], confidence: "high", evidence: { crossings: 6 } },
  { id: "f_12", kind: "door_missing", group: "doors", rooms: ["Den", "Kitchen"], barrier: { name: "Wall 3" }, confidence: "medium", evidence: { crossings: 4 } },
  { id: "f_13", kind: "open_space", group: "doors", rooms: ["Hall", "Kitchen"], confidence: "high", evidence: { crossings: 14, span_m: 3.5 } },
  { id: "f_14", kind: "door_unused", group: "doors", rooms: ["Den", "Hall"], barrier: { name: "Door 1" }, confidence: "medium", evidence: { cleans: 4 } },
];
const ANSWER = { findings: [], found_on: true, spots: 20, found: FOUND,
  done: [{ id: "f_20", kind: "opening", group: "doors", action: "answer", answer: "door_open", label: "Den / Hall", undo: true }] };

function kitFor(answer){
  const sent = [];
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const button = (text, act) => { const b = mk("button", null, text); b.addEventListener("click", async () => { await act(); }); return b; };
  const call = async (type, data) => { sent.push({ type, ...(data || {}) }); return type === "vacuum_findings" ? answer : { ...answer, found: [] }; };
  const doing = (fn) => async () => { try { await fn(); } catch (_) { /* the card toasts */ } };
  const C = { h: "", muted: "", row: "", warn: "" };
  return { kit: { mk, button, doing, call, C, api: {}, openCleanup: () => { sent.push({ type: "open-cleanup" }); } }, sent };
}

// The program off: nothing read, nothing drawn.
{
  const { kit, sent } = kitFor(ANSWER);
  check("off", F.foundPart(kit, { beacon: { rev: 3, on: false } }, {}) === null && F.foundPart(kit, {}, {}) === null && sent.length === 0, sent);
}
// The backend says off: nothing drawn, one read.
{
  const { kit, sent } = kitFor({ findings: [], found_on: false, found: [] });
  const st = {};
  F.foundPart(kit, { beacon: { rev: 3, on: true } }, st); await tick();
  const again = F.foundPart(kit, { beacon: { rev: 3, on: true } }, st);
  check("off", again === null && sent.length === 1 && sent[0].type === "vacuum_findings" && sent[0].card === true, sent);
}

// On: every kind in words, every placeholder filled, the right buttons.
{
  const { kit, sent } = kitFor(ANSWER);
  const st = {};
  F.foundPart(kit, { beacon: { rev: 1, on: true } }, st); await tick();
  const box = F.foundPart(kit, { beacon: { rev: 1, on: true } }, st);
  check("read-once", sent.filter(m => m.type === "vacuum_findings").length === 1, sent);
  const text = box ? box.textContent : "";
  check("words", box && text.includes("What the robovac found") && !/\{[a-z_]+\}/.test(text), text);
  for (const f of FOUND) {
    const [title, words] = F.words(f);
    check("words", title && words && !/\{[a-z_]+\}/.test(words) && text.includes(words), { kind: f.kind, words });
  }
  check("words", text.includes("Worth a look: its signal fits better 3.2 m from where the map has it.") && !/put it in|probably not where|take its placement/.test(text)
    && text.includes("The robovac goes through here between Hall and Kitchen (6 times). Is this a door, an open space, or a wall?")
    && text.includes("2 calibration points are named Den but lie in Kitchen"), text);
  const buttons = all(box, "button");
  const card = (id) => all(box, "div").find(d => d.getAttribute && d.getAttribute("data-found") === id);
  check("buttons", all(card("f_11"), "button").map(b => b.getAttribute("data-answer")).filter(Boolean).join() === "door_open,door_closed,open_space,wall,later");
  check("buttons", all(card("f_13"), "button").map(b => b.getAttribute("data-answer")).filter(Boolean).join() === "open_space,merge,wall,later");
  check("buttons", all(card("f_3"), "button").every(b => !b.getAttribute("data-answer") && !b.getAttribute("data-apply")));
  // A receiver and a suspected point are changed on the Cleanup card: the same list, its backup and its Undo.
  for (const id of ["f_1", "cu_AA", "f_10"]) check("buttons", all(card(id), "button").some(b => b.getAttribute("data-cleanup-open") === id), id);
  check("buttons", !text.includes("Move it there on the map") && text.includes("Keys") && !text.includes("[auto]") && text.includes("Seems moved, swapped or re-powered"), text);
  const links = all(box, "a").map(a => a.href);
  check("show-me", links.includes("/padspan-ha?view=maps&tab=edit&receiver=aa%3A00%3A00%3A00%3A00%3A01")
    && links.includes("/padspan-ha?view=calibration") && links.includes("/padspan-ha?view=maps&tab=edit"), links);
  await press(all(card("f_11"), "button").find(b => b.getAttribute("data-answer") === "door_open"));
  await press(all(card("f_1"), "button").find(b => b.getAttribute("data-cleanup-open") === "f_1"));
  check("acts", sent.slice(-1)[0].type === "open-cleanup", sent);
  await press(all(card("f_3"), "button").find(b => b.getAttribute("data-ignore") === "f_3"));
  await press(buttons.find(b => b.getAttribute("data-undo") === "f_20"));
  const acts = sent.filter(m => m.type === "vacuum_found_act").map(m => `${m.finding_id}:${m.action}:${m.answer || ""}`);
  check("acts", acts.join() === "f_11:answer:door_open,f_3:ignore:,f_20:undo:", acts);
  check("acts", text.includes("Den / Hall: door, usually open"), text);
}

// A refusal in this section's own words (not a run's), and a finding gone away read again.
{
  const { kit, sent } = kitFor(ANSWER);
  const said = [];
  kit.call = async (type, data) => { sent.push({ type, ...(data || {}) });
    if (type === "vacuum_found_act") { const e = new Error("That finding is no longer listed"); e.code = "not_found"; throw e; }
    return ANSWER; };
  kit.doing = (fn) => async () => { try { await fn(); } catch (e) { said.push(e.message); } };
  const st = {};
  F.foundPart(kit, { beacon: { rev: 1, on: true } }, st); await tick();
  const box = F.foundPart(kit, { beacon: { rev: 1, on: true } }, st);
  await press(all(box, "button").find(b => b.getAttribute("data-ignore") === "f_3"));
  F.foundPart(kit, { beacon: { rev: 1, on: true } }, st); await tick();
  check("refused", said.join() === "That is no longer in the list: it has been read again."
    && sent.filter(m => m.type === "vacuum_findings").length === 2, { said, sent });
  check("refused", Object.keys(F.FOUND_REFUSED).sort().join() === "backup_failed,no_answer,no_apply,not_found,undo_later_first");
}

// German.
{
  const lang = await I.useLanguage({ language: "de" }, ["robot"]);
  const { kit } = kitFor(ANSWER);
  const st = {};
  F.foundPart(kit, { beacon: { rev: 1, on: true } }, st); await tick();
  const de = F.foundPart(kit, { beacon: { rev: 1, on: true } }, st).textContent;
  check("german", lang === "de" && de.includes("Was der Saugroboter gefunden hat") && de.includes("Wie sicher: hoch")
    && de.includes("Der Saugroboter fährt hier zwischen Hall und Kitchen durch (6-mal).") && de.includes("2 Kalibrierpunkte heißen Den"), de);
  check("german", !de.includes("What the robovac found") && !de.includes("The robovac goes through") && !de.includes("How sure"), de);
}

console.log(JSON.stringify({ cases, failures }));
