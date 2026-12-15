// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// "New cleans start as" on the robovac's card (views/robovac_mode.js startRow, views/robovac_card.js), RUN on the real
// card against a fake Home Assistant: the choices shown, the one marked and what it does, the save with the robovac's
// id, a failed save, a robovac with no modes, a second robovac, a wall, someone who is no administrator, and German.
//
// usage: robovac_start_mode.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_start_mode.mjs <www/padspan-ha dir>"); process.exit(2); }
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
const RC = await import(pathToFileURL(join(WWW, "views", "robovac_card.js")).href);
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const sheet = () => all(document.body, "div").find(d => d.className === "ps-robovac-card");
const part = () => all(sheet(), "div").find(d => d.getAttribute("data-robovac") === "start-mode");
const segs = () => (part() ? all(part(), "button") : []);
const seg = (mode) => segs().find(b => b.getAttribute("data-start-mode") === mode);
const marked = () => segs().filter(b => b.getAttribute("aria-checked") === "true").map(b => b.getAttribute("data-start-mode")).join();
const press = async (b) => { for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await settle(); };

const STATUS = JSON.parse(readFileSync(new URL("../fixtures/robot/status_dreame.json", import.meta.url), "utf-8"));
const ATLAS = { shown: true, state: { status: "docked" }, presets: [{ id: "full" }], can: { start: true, rooms: false, pause: false, home: false } };
const APP = "PadSpan doesn't change cleans started in the robovac's own app.";

// A house whose robovacs keep their own choice, as the server does: robots {id: {start_mode, start_modes}}.
function house(robots, { admin = true, refuse = null } = {}) {
  const sent = [];
  const of = (msg) => robots[msg.robot || "1"];
  return {
    sent, user: { is_admin: admin },
    callWS: async (msg) => {
      sent.push(msg);
      if (msg.type === "padspan_ha/vacuum_robot_start_mode_set") {
        if (refuse) throw refuse;
        of(msg).start_mode = msg.mode;
      }
      if (msg.type === "padspan_ha/robot_vacuum_atlas") return ATLAS;
      const fleet = Object.keys(robots).length > 1 ? { fleet: Object.keys(robots).map(id => ({ id, name: `R${id}`, status: "docked" })) } : {};
      return { ...STATUS, ...fleet, driver: { ...STATUS.driver, ...of(msg) } };
    },
  };
}
const sets = (h) => h.sent.filter(m => m.type === "padspan_ha/vacuum_robot_start_mode_set");
async function open(hass, { robot, kiosk = false } = {}) {
  const toasts = [];
  RC.openRobovacCard({ hass, kiosk, toast: (m, bad) => toasts.push([m, !!bad]) }, { lines: [], ...(robot ? { robot } : {}) });
  await settle();
  return toasts;
}
const ALL = ["vacuum", "mop", "both"];

// Every choice, in order, joined in one group of its own; Last used marked until one is picked, and said in one line.
{
  await open(house({ 1: { start_mode: "last", start_modes: ALL } }));
  check("choices", segs().map(b => b.textContent).join("|") === "Vacuum|Mop|Vacuum + mop|✓ Last used", segs().map(b => b.textContent));
  const group = all(part(), "div").find(d => d.getAttribute("role") === "radiogroup");
  check("choices", group && group.getAttribute("aria-label") === "New cleans start as" && segs().every(b => b.getAttribute("role") === "radio"
    && b.type === "button"), "roles");
  check("marked", marked() === "last" && part().textContent.endsWith("PadSpan leaves the robovac's own mode as it is."), part().textContent);
  // Under what starts a clean, before the robovac's map.
  const text = sheet().textContent, at = (x) => text.indexOf(x);
  check("place", at("Full house") > 0 && at("Full house") < at("New cleans start as") && at("New cleans start as") < at("The robovac's map")
    && at("Setup and results") > at("New cleans start as"), text);
  RC.closeRobovacCard();
  // Each saved choice is the one marked, and says what it does and what it leaves alone.
  for (const [mode, line] of [["vacuum", "vacuums only"], ["mop", "mops only"], ["both", "vacuums and mops"]]) {
    await open(house({ 1: { start_mode: mode, start_modes: ALL } }));
    check("marked", marked() === mode && part().textContent.endsWith(`Every clean PadSpan starts ${line}, whatever mode the robovac was left in. ${APP}`), part().textContent);
    RC.closeRobovacCard();
  }
}

// Only what the robovac offers; a choice saved that it can't be set to now stays marked (its cleans are refused, not
// started in another mode), with Last used beside it to get out.
{
  await open(house({ 1: { start_mode: "last", start_modes: ["vacuum"] } }));
  check("offered", segs().map(b => b.textContent).join("|") === "Vacuum|✓ Last used" && marked() === "last", segs().map(b => b.textContent));
  RC.closeRobovacCard();
  await open(house({ 1: { start_mode: "mop", start_modes: ["vacuum"] } }));
  check("offered", segs().map(b => b.textContent).join("|") === "Vacuum|✓ Mop|Last used" && marked() === "mop", segs().map(b => b.textContent));
  RC.closeRobovacCard();
}

// None offered, a status without the field, and a robovac at its own address: nothing shown.
{
  for (const r of [{ start_mode: "last", start_modes: [] }, { start_mode: undefined, start_modes: undefined }]) {
    await open(house({ 1: r }));
    check("none", !!sheet() && !part() && !sheet().textContent.includes("New cleans start as"), sheet().textContent);
    RC.closeRobovacCard();
  }
  const h = house({ 1: {} }), was = h.callWS;
  h.callWS = async (m) => { const s = await was(m); if (s.driver) delete s.driver; return s; };
  await open(h);
  check("none", !!sheet() && !part(), "at its address");
  RC.closeRobovacCard();
}

// A press saves at once and marks it; the one marked sends nothing. One robovac: no id in the request.
{
  const h = house({ 1: { start_mode: "last", start_modes: ALL } });
  const toasts = await open(h);
  await press(seg("last"));
  check("save", sets(h).length === 0, sets(h));
  await press(seg("vacuum"));
  check("save", JSON.stringify(sets(h)) === JSON.stringify([{ type: "padspan_ha/vacuum_robot_start_mode_set", mode: "vacuum" }])
    && marked() === "vacuum" && !toasts.length, [sets(h), toasts]);
  await press(seg("last"));
  check("save", sets(h).length === 2 && sets(h)[1].mode === "last" && marked() === "last", sets(h));
  // It never touches the robovac itself: no start, pause or clean sent.
  check("save", !h.sent.some(m => ["padspan_ha/vacuum_robot_control", "padspan_ha/robot_vacuum_clean"].includes(m.type)), h.sent);
  RC.closeRobovacCard();
}

// A failed save: the server's words, and the old choice marked again.
{
  const h = house({ 1: { start_mode: "mop", start_modes: ALL } }, { refuse: Object.assign(new Error("The disk is full"), { code: "storage" }) });
  const toasts = await open(h);
  await press(seg("vacuum"));
  check("failed", sets(h).length === 1 && JSON.stringify(toasts) === JSON.stringify([["The disk is full", true]]) && marked() === "mop", [toasts, marked()]);
  RC.closeRobovacCard();
}

// A second robovac in the house: its own choice, its id with the save, the first one's left alone.
{
  const robots = { 1: { start_mode: "vacuum", start_modes: ALL }, 2: { start_mode: "last", start_modes: ["vacuum", "mop"] } };
  const h = house(robots);
  await open(h, { robot: "2" });
  check("second", segs().map(b => b.textContent).join("|") === "Vacuum|Mop|✓ Last used", segs().map(b => b.textContent));
  await press(seg("mop"));
  check("second", JSON.stringify(sets(h)) === JSON.stringify([{ type: "padspan_ha/vacuum_robot_start_mode_set", mode: "mop", robot: "2" }])
    && marked() === "mop" && robots[1].start_mode === "vacuum", [sets(h), robots]);
  RC.closeRobovacCard();
}

// On a wall it is there (a start from the wall goes by it); for someone who is no administrator, not.
{
  await open(house({ 1: { start_mode: "vacuum", start_modes: ALL } }), { kiosk: true });
  check("who", marked() === "vacuum", "wall");
  RC.closeRobovacCard();
  const h = house({ 1: { start_mode: "vacuum", start_modes: ALL } }, { admin: false });
  await open(h);
  check("who", !!sheet() && !part() && sheet().textContent.includes("Only an administrator") && !h.sent.length, sheet().textContent);
  RC.closeRobovacCard();
}

// A chip pressed before a start is that clean's mode, once: the start says so, the one after goes by the standing choice.
{
  const M = await import(pathToFileURL(join(WWW, "views", "robovac_mode.js")).href);
  const real = Date.now;
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b), go = { action: "start" };
  check("pick", same(M.withPick("1", go, "vacuum"), go), "nothing pressed");
  M.notePick("1", "mop");
  check("pick", same(M.withPick("1", go, "vacuum"), { ...go, mode_picked: "mop" }) && same(M.withPick("2", go, "vacuum"), go)
    && same(M.withPick("1", go, "last"), go) && same(M.withPick("1", go, undefined), go), "its own robovac only, and only with a standing choice");
  const mode = { now: "mop", opts: { vacuum: "v", mop: "m", both: "b" } };
  check("pick", M.modeNote(mode, "vacuum", "1") === "For the next clean only. After it, new cleans start as: Vacuum"
    && M.modeNote(mode, "vacuum", "2") === "The next clean PadSpan starts: Vacuum (New cleans start as, on the robovac's card)"
    && M.modeNote(mode, "mop", "2") === "" && M.modeNote(mode, "last", "1") === "" && M.modeNote(null, "vacuum", "1") === "", "the line under the chips");
  Date.now = () => real() + M.PICK_MS + 1;
  check("pick", !M.picked("1") && same(M.withPick("1", go, "vacuum"), go), "a chip pressed long ago decides nothing");
  Date.now = real;
  M.notePick("1", "mop"); M.pickUsed("1");
  check("pick", !M.picked("1"), "spent once the clean has started");
  // On the card: Mop pressed, then Start, then Start again.
  const h = house({ 1: { start_mode: "vacuum", start_modes: ALL } });
  const ent = STATUS.driver.entity_id, sel = "select.r_cleaning_mode";
  h.entities = { [ent]: { device_id: "d" }, [sel]: { device_id: "d", translation_key: "cleaning_mode" } };
  h.states = { [ent]: { state: "docked", attributes: {} }, [sel]: { state: "sweeping", attributes: { options: ["sweeping", "mopping", "sweeping_and_mopping"] } } };
  h.callService = async (_d, _s, data) => { h.states[sel] = { ...h.states[sel], state: data.option }; };
  await open(h);
  const find = (txt) => all(sheet(), "button").find(b => b.textContent === txt);
  const chip = () => all(sheet(), "button").find(b => b.getAttribute("data-mode") === "mop");
  check("pick", !!chip() && !!find("Start"), sheet().textContent);
  await press(chip());
  check("pick", sheet().textContent.includes("For the next clean only. After it, new cleans start as: Vacuum"), sheet().textContent);
  await press(find("Start")); await press(find("Start"));
  const starts = h.sent.filter(m => m.type === "padspan_ha/vacuum_robot_control");
  check("pick", starts.length === 2 && starts[0].mode_picked === "mop" && !("mode_picked" in starts[1]), starts);
  // Left in Mop by that clean: the chip it is set to already, pressed, means the next clean is to mop too.
  check("pick", chip().textContent === "✓ Mop", chip().textContent);
  await press(chip());
  check("pick", sheet().textContent.includes("For the next clean only. After it, new cleans start as: Vacuum"), sheet().textContent);
  await press(find("Start"));
  check("pick", h.sent.filter(m => m.type === "padspan_ha/vacuum_robot_control")[2].mode_picked === "mop", h.sent);
  // A standing choice made after a chip was pressed is the newer word: the chip no longer counts.
  await press(chip()); await press(seg("both")); await press(find("Start"));
  check("pick", !("mode_picked" in h.sent.filter(m => m.type === "padspan_ha/vacuum_robot_control")[3]), h.sent);
  RC.closeRobovacCard();
}

// Its words in German, French and Dutch.
for (const [lang, want] of [["de", "Neue Reinigungen starten mit|✓ Saugen|Wischen|Saugen + Wischen|Zuletzt genutzt"],
  ["fr", "Les nouveaux nettoyages démarrent en|✓ Aspirer|Laver|Aspirer + laver|Dernier utilisé"],
  ["nl", "Nieuwe schoonmaakbeurten starten met|✓ Zuigen|Dweilen|Zuigen + dweilen|Laatst gebruikt"]]) {
  const got = await I.useLanguage({ language: lang, locale: { language: lang } }, ["aboard2", "robot"]);
  await open(house({ 1: { start_mode: "vacuum", start_modes: ALL } }));
  const said = [all(part(), "div")[0].textContent, ...segs().map(b => b.textContent)].join("|");
  check("languages", got === lang && said === want && !part().textContent.includes("robovac"), [got, part().textContent]);
  RC.closeRobovacCard();
}

console.log(JSON.stringify({ cases, failures }));
