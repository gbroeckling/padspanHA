// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The robovac card's Set up step (views/robovac_setup.js; robot_driver_plan.md §15, the WP5 note of
// robot_contracts.md and its §25), RUN in the real card against a fake Home Assistant connection and the contract's
// fixture statuses (tests/fixtures/robot/status_dreame_setup.json, status_dreame_mapping.json; the setup block is
// the driver block's): Map this floor asked and sent (padspan_ha/robot_setup map), refused before it is pressed and
// when the server refuses, in a mapping's words; Map again over a saved map asked with what it can cost; its
// progress while it maps, and the rooms read again once it ends and again once its map is saved; no map saved said;
// the robot's rooms named from the floor plan after a review (robot_setup names), only once the card's map check
// has read the map it has now, and never while that check says the map moved; or its rooms said to come from the
// plan as zones; its rooms matched to yours by the floor they share, split along your wall, merged or numbered, all
// asked once (robot_setup names with splits and merges); naming said to wait for its saved map; nothing without a
// setup block, on a wall or for someone who is not an administrator; and German.
//
// usage: robovac_setup.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: robovac_setup.mjs <www/padspan-ha dir>"); process.exit(2); }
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
const FIX = (name) => JSON.parse(readFileSync(new URL(`../fixtures/robot/${name}.json`, import.meta.url), "utf-8"));
const READY = FIX("status_dreame_setup"), MAPPING = FIX("status_dreame_mapping");
const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
const all = (n, tag, out = []) => { for (const c of n.children || []) { if (c.localName === tag) out.push(c); all(c, tag, out); } return out; };
const sheet = () => all(document.body, "div").find(d => d.className === "ps-robovac-card");
const part = () => all(sheet(), "div").find(d => d.getAttribute && d.getAttribute("data-robovac") === "setup");
const btn = (label) => all(sheet(), "button").find(b => b.textContent === label);
const press = async (b) => { if (!b) return; for (const f of (b._listeners.click || []).slice()) await f({ stopPropagation() {}, preventDefault() {}, target: b }); await tick(); };
const pick = (sel, value) => { sel.value = value; for (const f of sel._listeners.change || []) f({}); };
// A status like the fixture's, with its driver block's setup block changed (and any top-level key). A saved map is
// lined up with the floor unless the case says otherwise (robot_lineup.status_of: the fixture's link is on).
const LINKED = { state: "linked", relink: true, suggestion: null, auto: null };
const setup = (over, base = READY, top = {}) => ({ ...base, ...top, driver: { ...base.driver, setup: { ...base.driver.setup,
  ...(over.map === "saved" && !("lineup" in over) ? { lineup: LINKED } : {}), ...over } } });
// A read without the rooms has none of their keys (ws_vacuum._robot_status).
const noRooms = (s) => { const o = { ...s }; delete o.rooms; delete o.zone_rooms; delete o.map_check; return o; };
const NAMES = [{ segment_id: "1", robot_name: "Room 1", room: "Kitchen" }, { segment_id: "2", robot_name: "Room 2", room: "" },
  { segment_id: "3", robot_name: "Entry", room: "Entry" }];
const SAVED = setup({ map: "saved", map_count: 1, names: NAMES });

/** A fake connection: status() answers each vacuum_robot_status; refuse(msg) may throw for any other. */
function fakeHass(status, admin = true, refuse = null, answer = null) {
  const sent = [];
  return {
    sent,
    user: { is_admin: admin },
    callWS: async (msg) => {
      sent.push(msg);
      if (refuse) { const e = refuse(msg); if (e) throw e; }
      if (msg.type === "padspan_ha/vacuum_robot_status") return typeof status === "function" ? status(msg) : status;
      return (answer && answer(msg)) || { ok: true };
    },
  };
}
async function open(status, { admin = true, kiosk = false, refuse = null, answer = null } = {}) {
  const hass = fakeHass(status, admin, refuse, answer), toasts = [];
  RC.openRobovacCard({ hass, kiosk, toast: (m, bad) => toasts.push([m, !!bad]) }, { lines: [] });
  await tick(); await tick();
  return { hass, toasts };
}
const controls = (h) => h.sent.filter(m => m.type === "padspan_ha/robot_setup");
const reads = (h) => h.sent.filter(m => m.type === "padspan_ha/vacuum_robot_status");
const refusal = (code, message) => Object.assign(new Error(message), { code });

// The owner's P10 on its dock, charging, its map lined up and not saved: Map this floor is asked, then sent alone.
{
  const { hass, toasts } = await open(READY);
  const text = part() ? part().textContent : "";
  check("setup-map", text.includes("Set up") && text.includes("1. Map this floor") && text.includes("2. Line it up with your floor")
    && text.includes("3. Name the rooms from your floor plan") && text.includes("4. Back up its map")
    && text.includes("5. Cleaning presets") && text.includes("✗ The robovac has not saved a map yet"), text);
  // After What works with this robot, as one section of the card.
  const all_ = sheet().textContent;
  check("setup-map", all_.indexOf("What works with this robovac") < all_.indexOf("1. Map this floor"), all_);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(btn("Map this floor"));
  check("setup-map", asked && asked.startsWith("Send the robovac to map this floor?") && controls(hass).length === 0, { asked, sent: hass.sent });
  globalThis.confirm = () => true;
  check("setup-map", btn("Map this floor").disabled === false, "the button is free");
  await press(btn("Map this floor"));
  const c = controls(hass);
  check("setup-map", c.length === 1 && c[0].action === "map" && Object.keys(c[0]).join() === "type,action", c);
  check("setup-map", toasts.some(([m, bad]) => !bad && m === "Mapping started: leave the robovac be until it is back on its dock."), toasts);
  // Nothing goes through the card's own control command.
  check("setup-map", !hass.sent.some(m => m.type === "padspan_ha/vacuum_robot_control"), hass.sent);
  RC.closeRobovacCard();
}

// Refused before it is pressed (the leave-dock rule, driver.setup.can_map), and when the server refuses: a mapping's
// words, never a run's.
{
  const { hass } = await open(setup({ can_map: "not_charging" }));
  const b = btn("Map this floor");
  check("setup-refused", b && b.disabled === true && part().textContent.includes("Mapping needs the robovac charging on its dock, so it never runs flat away from it"), part().textContent);
  await press(b);
  check("setup-refused", controls(hass).length === 0, hass.sent);
  RC.closeRobovacCard();
  await open(setup({ can_map: "battery_low_run" }));
  check("setup-refused", part().textContent.includes("Mapping needs the robovac at 40 % or more: let it charge on its dock first."), part().textContent);
  RC.closeRobovacCard();
  await open(setup({ can_map: "robot_busy" }));
  check("setup-refused", part().textContent.includes("The robovac is busy (cleaning, paused or on its way home)"), part().textContent);
  RC.closeRobovacCard();
  await open(setup({ can_map: "unavailable" }));
  check("setup-refused", btn("Map this floor").disabled === true && part().textContent.includes("Home Assistant says the robovac is unavailable."), part().textContent);
  RC.closeRobovacCard();
  // The server says no on the press (the robot's state changed since the read).
  const r = await open(READY, { refuse: (m) => (m.type === "padspan_ha/robot_setup"
    ? refusal("battery_low_run", "Mapping needs the robovac at 40 % or more: let it charge first") : null) });
  await press(btn("Map this floor"));
  check("setup-refused", r.toasts.some(([m, bad]) => bad && m === "Mapping needs the robovac at 40 % or more: let it charge on its dock first."), r.toasts);
  RC.closeRobovacCard();
  const r2 = await open(READY, { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal("ha_refused", "x") : null) });
  await press(btn("Map this floor"));
  check("setup-refused", r2.toasts.some(([m, bad]) => bad && m === "Home Assistant could not pass that on to the robovac."), r2.toasts);
  RC.closeRobovacCard();
  // A robot PadSpan can't send to map (its integration has no fast-mapping button): said, no button.
  await open(setup({ can_map: "not_supported" }));
  check("setup-refused", !btn("Map this floor") && !btn("Map again") && part().textContent.includes("This robovac can't be sent to map from PadSpan: map the floor in its own app."), part().textContent);
  RC.closeRobovacCard();
}

// While it maps: area, battery and time, no button, no reading of the rooms; when it ends away from its dock, said
// with Map again, and its rooms read again.
{
  let now = MAPPING;
  const { hass } = await open(() => now);
  const text = part().textContent;
  check("setup-progress", text.includes("Mapping this floor: 24 m² so far · battery 61 % · 7 minutes so far")
    && text.includes("It saves its map once it is back on its dock by itself") && !btn("Map this floor") && !btn("Map again"), text);
  // The card's own reads go on without the rooms meanwhile.
  await flush(1);
  check("setup-progress", reads(hass).length === 2 && reads(hass)[1].rooms === undefined, reads(hass));
  // It stopped away from its dock (its battery ran out) and saved nothing: said, with Map again, once it has power.
  now = setup({ can_map: "not_charging", stopped_away: true });
  await flush(1);
  const t2 = part().textContent;
  check("setup-progress", t2.includes("The robovac has stopped away from its dock and is not charging (its battery may have run out), so no map was saved.")
    && btn("Map again") && btn("Map again").disabled === true && t2.includes("✗ The robovac has not saved a map yet"), t2);
  await flush(1);
  check("setup-progress", reads(hass)[3].rooms === true, reads(hass));   // the map it made: its rooms read again
  RC.closeRobovacCard();
}

// Mapping again over a saved map: asked with what it can cost (its saved map, its rooms' names, the line-up), a
// second button, not the step's first.
{
  const { hass } = await open(SAVED);
  const b = btn("Map again");
  check("setup-again", b && !btn("Map this floor") && part().textContent.includes("✓ The robovac has saved its map.") && !part().textContent.includes("not saved"), part().textContent);
  check("setup-again", b && !b.style.cssText.includes("#2d6a4f"), b && b.style.cssText);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(b);
  check("setup-again", asked && asked.startsWith("Map this floor again?") && asked.includes("can take the place of the one it has saved")
    && asked.includes("its rooms' names") && asked.includes("lined up with your floor again") && controls(hass).length === 0, asked);
  globalThis.confirm = () => true;
  await press(btn("Map again"));
  check("setup-again", controls(hass).length === 1 && controls(hass)[0].action === "map", controls(hass));
  RC.closeRobovacCard();
  // A first mapping keeps the first question.
  asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await open(READY);
  await press(btn("Map this floor"));
  check("setup-again", asked && asked.startsWith("Send the robovac to map this floor?") && !asked.includes("take the place"), asked);
  globalThis.confirm = () => true;
  RC.closeRobovacCard();
}

// The review's case: a mapping run ends with no rooms yet, and its map is saved a little later. The rooms are read
// again at each, and the naming list comes once its map check has read the saved map, without closing the card.
{
  let now = MAPPING;
  const { hass } = await open((msg) => (msg.rooms ? now : noRooms(now)));
  await flush(1);                                     // mapping: a read without the rooms
  now = setup({});                                    // mapping stopped, its map not saved yet
  await flush(1);
  check("setup-saved", !all(part(), "select").length && part().textContent.includes("so its rooms come from your floor plan"), part().textContent);
  await flush(1);                                     // the rooms read again: the map it made
  now = SAVED;                                        // saved, with rooms of its own
  await flush(1);                                     // a read without the rooms: saved now, the check not read yet
  const t1 = part().textContent;
  check("setup-saved", t1.includes("✓ The robovac has saved its map.") && t1.includes("Checking the robovac's map against your floor…")
    && !all(part(), "select").length && !btn("Name them on the robovac") && !t1.includes("has no rooms of its own yet"), t1);
  await flush(1);                                     // the rooms and the map check read again
  const sels = all(part(), "select");
  check("setup-saved", sels.length === 3 && sels.map(s => s.value).join("|") === "Kitchen||Entry" && btn("Name them on the robovac"), sels.map(s => s.value));
  const r = reads(hass).map(m => !!m.rooms);
  check("setup-saved", JSON.stringify(r) === JSON.stringify([true, false, false, true, false, true]), r);
  RC.closeRobovacCard();
}

// Its own rooms: each with the plan's room it lies in, checked, then named on the robot; the choices outlive a redraw.
{
  let named = false;
  const { hass, toasts } = await open((msg) => {
    const s = named ? setup({ map: "saved", map_count: 1, names: NAMES.map(g => ({ ...g, robot_name: g.segment_id === "1" ? "Kitchen" : g.segment_id === "2" ? "Laundry" : g.robot_name })) }) : SAVED;
    return msg.rooms ? s : noRooms(s);
  });
  const sels = all(part(), "select");
  check("setup-name", sels.length === 3 && sels.map(s => s.value).join("|") === "Kitchen||Entry"
    && sels[0].children.map(o => o.textContent).join("|") === "(keep its name)|Kitchen|Dining|Entry|Laundry|Powder room", sels.map(s => s.value));
  check("setup-name", part().textContent.includes("Room 1 →") && part().textContent.includes("Each of the robovac's rooms gets the room of your floor plan it lies in."), part().textContent);
  if (sels[1]) pick(sels[1], "Laundry");
  // A read without the rooms draws the card again: the list stays, with the choice made.
  await flush(1);
  const again = all(part(), "select");
  check("setup-name", again.length === 3 && again[1].value === "Laundry", again.map(s => s.value));
  named = true;
  await press(btn("Name them on the robovac"));
  const c = controls(hass);
  check("setup-name", c.length === 1 && c[0].action === "names" && Object.keys(c[0]).join() === "type,action,names"
    && JSON.stringify(c[0].names) === JSON.stringify([{ segment_id: "1", name: "Kitchen" }, { segment_id: "2", name: "Laundry" }]), c);
  check("setup-name", toasts.some(([m, bad]) => !bad && m === "Named 2 rooms on the robovac"), toasts);
  // Their new names come with the next read, the list starts from them, and the rooms are read again.
  const after = all(part(), "select");
  check("setup-name", after.map(s => s.value).join("|") === "Kitchen||Entry" && part().textContent.includes("Laundry →"), after.map(s => s.value));
  await flush(1);
  check("setup-name", reads(hass)[reads(hass).length - 1].rooms === true && all(part(), "select").length === 3, reads(hass));
  // Nothing to change: said, nothing sent.
  const n = controls(hass).length;
  await press(btn("Name them on the robovac"));
  check("setup-name", controls(hass).length === n && toasts.some(([m]) => m === "Its rooms already have these names."), toasts);
  RC.closeRobovacCard();
  // The server refuses the names: in words.
  for (const [code, said] of [["not_supported", "This robovac's rooms can't be renamed from PadSpan."],
    ["segment_gone", "One of those rooms is no longer on the robovac's map: check the list again."],
    ["map_not_saved", "The robovac has not saved its map yet, so its rooms can't be named: let it finish a mapping run on its dock."]]) {
    const r = await open(SAVED, { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal(code, "x") : null) });
    if (all(part(), "select")[1]) pick(all(part(), "select")[1], "Laundry");
    await press(btn("Name them on the robovac"));
    check("setup-name", r.toasts.some(([m, bad]) => bad && m === said), [code, r.toasts]);
    RC.closeRobovacCard();
  }
}

// Its map moved since it was lined up (or that can't be told; the card's map check, read with the rooms): nothing is
// suggested and nothing renamed, only the way to line it up again. While it maps, nothing is named either.
{
  for (const code of ["map_changed", "map_unknown"]) {
    const { hass } = await open((msg) => (msg.rooms ? { ...SAVED, map_check: code } : noRooms(SAVED)));
    const text = part().textContent;
    const a = all(part(), "a").find(x => x.textContent.startsWith("The robovac's map has moved since it was lined up with your floor"));
    check("setup-moved", a && a.href === "/padspan-ha?view=maps&tab=rooms" && !all(part(), "select").length && !btn("Name them on the robovac")
      && !text.includes("Room 1 →"), [code, text]);
    await flush(1);
    check("setup-moved", !all(part(), "select").length && controls(hass).length === 0, code);
    RC.closeRobovacCard();
  }
  await open(setup({ map: "saved", map_count: 1, names: NAMES, mapping: MAPPING.driver.setup.mapping, can_map: "robot_busy" }));
  check("setup-moved", !all(part(), "select").length && part().textContent.includes("Its rooms are named once it is back on its dock with its map saved."), part().textContent);
  RC.closeRobovacCard();
}

// No rooms of its own (the owner's P10 today): they come from the plan, as zones. Not lined up yet: that comes first.
{
  await open(READY);
  const text = part().textContent;
  check("setup-zones", text.includes("The robovac's map has no rooms of its own yet, so its rooms come from your floor plan: presets clean each of them as a zone.")
    && all(part(), "select").length === 0 && !btn("Name them on the robovac"), text);
  RC.closeRobovacCard();
  await open({ ...READY, presets: { ...READY.presets, can_zones: false } });
  check("setup-zones", part().textContent.includes("so only Full house can be offered."), part().textContent);
  RC.closeRobovacCard();
  // Saved, not lined up yet: its rooms wait for step 2 (the card's own line-up); a status with no line-up block keeps
  // the way to Mapping's import.
  await open(setup({ lineup: { state: "needed", relink: false, suggestion: null, auto: null } }, SAVED, { link: { ...READY.link, map: false, on: false, kept_rooms: false } }));
  check("setup-zones", part().textContent.includes("Its rooms are named once its saved map is lined up with your floor (step 2).")
    && !part().textContent.includes("as a zone") && !all(part(), "select").length, part().textContent);
  RC.closeRobovacCard();
  await open(setup({ lineup: null }, SAVED, { link: { ...READY.link, map: false, on: false, kept_rooms: false } }));
  const a = all(part(), "a").find(x => x.textContent.startsWith("First line the robovac's map up with your floor"));
  check("setup-zones", a && a.href === "/padspan-ha?view=maps&tab=rooms" && !part().textContent.includes("as a zone") && !all(part(), "select").length, part().textContent);
  RC.closeRobovacCard();
}

// No setup block in the driver block (a robot running Valetudo, or one that can't be set up from here, or a setup
// block outside the driver block), a wall, someone not an administrator: no Set up at all.
{
  const { hass } = await open(FIX("status_dreame"));
  check("setup-absent", !part() && !sheet().textContent.includes("1. Map this floor"), sheet().textContent);
  RC.closeRobovacCard();
  await open(FIX("status_rest"));
  check("setup-absent", !part(), sheet().textContent);
  RC.closeRobovacCard();
  await open({ ...FIX("status_dreame"), setup: READY.driver.setup });
  check("setup-absent", !part(), sheet().textContent);
  RC.closeRobovacCard();
  const w = await open(READY, { kiosk: true });
  check("setup-absent", !part() && all(sheet(), "select").length === 0 && !btn("Map this floor"), sheet().textContent);
  RC.closeRobovacCard();
  const na = await open(READY, { admin: false });
  check("setup-absent", !part() && na.hass.sent.length === 0, na.hass.sent);
  RC.closeRobovacCard();
  check("setup-absent", controls(hass).length === 0 && controls(w.hass).length === 0, "nothing sent");
}

// A working map it hasn't saved (the owner's P10, 2026-11-29: its map camera shows map 2, not empty; has_saved_map
// false, map_count 0, no rooms): said as such, Map this floor stays the step (primary), and naming says why it has to
// wait. Only a saved map or rooms of its own make Map this floor a second choice ("Map again").
{
  const primary = (b) => !!b && /2d6a4f/i.test(b.style.cssText || "");
  await open(setup({ working: true, has_rooms: false }));
  let text = part().textContent;
  check("setup-working", text.includes("✗ The robovac has a working map but hasn't saved it, so it has no rooms of its own yet. Map this floor saves the map and divides it into rooms; then step 3 gives them your room names.")
    && !text.includes("The robovac has not saved a map yet") && primary(btn("Map this floor")) && !btn("Map again"), text);
  check("setup-working", text.includes("Naming isn't available yet: the robovac has no rooms of its own until it has saved its map (step 1)."), text);
  RC.closeRobovacCard();
  // Rooms of its own on a map it reports unsaved: the map counts as done; Map again is there, not pressed for.
  await open(setup({ working: true, has_rooms: true }));
  text = part().textContent;
  check("setup-working", btn("Map again") && !primary(btn("Map again")) && !btn("Map this floor") && !text.includes("Naming isn't available yet")
    && !text.includes("has a working map but hasn't saved it"), text);
  RC.closeRobovacCard();
  // Saved (the fixture's names): Map again, a second choice, as before.
  await open((msg) => (msg.rooms ? { ...SAVED, map_check: null } : noRooms(SAVED)));
  check("setup-working", btn("Map again") && !primary(btn("Map again")), part().textContent);
  RC.closeRobovacCard();
  // The fixture as it is (no working map flagged): the words of before, Map this floor primary.
  await open(READY);
  text = part().textContent;
  check("setup-working", text.includes("✗ The robovac has not saved a map yet") && primary(btn("Map this floor")) && text.includes("Naming isn't available yet"), text);
  RC.closeRobovacCard();
}

// Its rooms matched to yours by the floor they share (robot_names.py; the owner, 2026-11-29): one of its rooms over
// your Laundry and Pantry, split along your wall unless kept as one; two of its rooms in your Living Room, merged or
// numbered; one in none of your rooms, its own name kept. One question says it all before anything is sent.
const MATCHED = [
  { segment_id: "1", robot_name: "Room 1", room: "Laundry", case: "split", rooms: ["Laundry", "Pantry"], group: [], wall: true, merge: false },
  { segment_id: "2", robot_name: "Room 2", room: "Living Room", case: "several", rooms: ["Living Room"], group: ["3", "2"], wall: false, merge: true },
  { segment_id: "3", robot_name: "Room 3", room: "Living Room", case: "several", rooms: ["Living Room"], group: ["3", "2"], wall: false, merge: true },
  { segment_id: "4", robot_name: "Room 4", room: "Kitchen", case: "one", rooms: ["Kitchen"], group: [], wall: false, merge: false },
  { segment_id: "5", robot_name: "Deck", room: "", case: "none", rooms: [], group: [], wall: false, merge: false },
];
const MATCH = setup({ map: "saved", map_count: 1, names: MATCHED, names_from: "boxes" });
{
  const { hass, toasts } = await open(MATCH);
  const text = part().textContent;
  check("setup-split", text.includes("Laundry and Pantry are one room on the robovac.") && text.includes("Room 3 and Room 2 are all in your Living Room:")
    && text.includes("It lies in none of your rooms, so it keeps its own name unless you pick one.")
    && text.includes("PadSpan matched the robovac's rooms by their outer edges only.") && !text.includes("Room 2 →"), text);
  const row1 = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-segment") === "1");
  const [how1, name1] = all(row1, "select");
  check("setup-split", how1 && how1.value === "split" && name1.disabled === true
    && how1.children.map(o => o.textContent).join("|") === "Split it along your wall into Laundry and Pantry|Keep it one room", how1 && how1.children.map(o => o.textContent));
  const grp = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-group") === "3,2");
  const g = all(grp, "select")[0];
  check("setup-merge", g && g.value === "number" && g.children.map(o => o.textContent).join("|") === "Name them Living Room and Living Room 2|Merge them into one Living Room", g && g.children.map(o => o.textContent));
  pick(g, "merge");
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(btn("Name them on the robovac"));
  check("setup-split", asked && asked.includes("Laundry and Pantry are one room on the robovac: split it along your wall?")
    && asked.includes("Room 3 and Room 2 are all your Living Room on the robovac: merge them into one?")
    && asked.includes("Then name 4 rooms on the robovac.") && asked.includes("Its cleaning presets made of these rooms may need setting up again.")
    && controls(hass).length === 0, asked);
  globalThis.confirm = () => true;
  await press(btn("Name them on the robovac"));
  const c = controls(hass);
  check("setup-split", c.length === 1 && JSON.stringify(c[0]) === JSON.stringify({ type: "padspan_ha/robot_setup", action: "names",
    names: [{ segment_id: "4", name: "Kitchen" }], splits: ["1"], merges: [["3", "2"]] }), c);
  check("setup-split", toasts.some(([m, bad]) => !bad && m === "Named 4 rooms on the robovac"), toasts);
  RC.closeRobovacCard();
}
// Kept as one room, numbered (as pre-selected), the deck given a name: names only, nothing split or merged.
{
  const { hass } = await open(MATCH);
  const row1 = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-segment") === "1");
  const [how1, name1] = all(row1, "select");
  pick(how1, "one");
  check("setup-merge", name1.disabled === false && name1.value === "Laundry", name1.value);
  pick(all(all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-segment") === "5"), "select")[0], "Kitchen");
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return true; };
  await press(btn("Name them on the robovac"));
  const c = controls(hass);
  check("setup-merge", c.length === 1 && Object.keys(c[0]).join() === "type,action,names" && JSON.stringify(c[0].names) === JSON.stringify([
    { segment_id: "1", name: "Laundry" }, { segment_id: "2", name: "Living Room 2" }, { segment_id: "3", name: "Living Room" },
    { segment_id: "4", name: "Kitchen" }, { segment_id: "5", name: "Kitchen" }]) && asked === "Then name 5 rooms on the robovac.", [c, asked]);
  globalThis.confirm = () => true;
  RC.closeRobovacCard();
  // Two of its rooms that don't touch: numbered only. No wall between the two rooms it covers: the larger's name.
  const apart = MATCHED.map(g => (g.case === "several" ? { ...g, merge: false } : g.case === "split" ? { ...g, wall: false } : g));
  await open(setup({ map: "saved", map_count: 1, names: apart, names_from: "map_data" }));
  const t2 = part().textContent;
  const g2 = all(all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-group") === "3,2"), "select")[0];
  const r1 = all(all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-segment") === "1"), "select");
  check("setup-merge", g2.children.length === 1 && g2.value === "number" && t2.includes("They don't touch on the robovac's map, so it can't merge them.")
    && r1.length === 1 && r1[0].value === "Laundry" && t2.includes("It covers Laundry and Pantry, and your floor plan has no wall between them")
    && !t2.includes("outer edges only"), t2);
  RC.closeRobovacCard();
  // The server says the rooms changed, or the robot never showed the split: in words.
  for (const [code, said] of [["rooms_changed", "The robovac's rooms have changed since the list was drawn: check the list again."],
    ["map_edit_unseen", "The robovac has not shown that change on its map yet: open its card again in a minute, or make the change in its app."]]) {
    const r = await open(MATCH, { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal(code, "x") : null) });
    await press(btn("Name them on the robovac"));
    check("setup-merge", r.toasts.some(([m, bad]) => bad && m === said), [code, r.toasts]);
    RC.closeRobovacCard();
  }
}
// Its map not saved (the owner's P10 today): naming waits for its rooms, which come with its saved map. Saved, read,
// and none matched (its camera could not be read): said.
{
  await open(READY);
  check("setup-unsaved", part().textContent.includes("Naming isn't available yet: the robovac has no rooms of its own until it has saved its map (step 1).")
    && !part().textContent.includes("Name rooms needs") && !btn("Name them on the robovac"), part().textContent);
  RC.closeRobovacCard();
  await open(setup({ map: "saved", map_count: 1, names: [] }));
  check("setup-unsaved", part().textContent.includes("PadSpan couldn't read the robovac's rooms from its map camera")
    && !part().textContent.includes("Name rooms needs") && !part().textContent.includes("Naming isn't available yet")
    && !btn("Name them on the robovac"), part().textContent);
  RC.closeRobovacCard();
}

// In German.
{
  const lang = await I.useLanguage({ language: "de" }, ["robot", "robot2", "aboard2"]);
  await open(setup({ can_map: "not_charging" }));
  const text = part().textContent;
  check("setup-german", lang === "de" && text.includes("Einrichten") && text.includes("1. Dieses Stockwerk kartieren") && btn("Dieses Stockwerk kartieren")
    && text.includes("Zum Kartieren muss der Saugroboter in seiner Station laden") && !text.includes("Map this floor") && !text.includes("Set up")
    && text.includes("Benennen geht noch nicht: Der Saugroboter hat erst eigene Räume, wenn er seine Karte gespeichert hat (Schritt 1).")
    && !text.includes("Zum Benennen braucht es"), text);
  RC.closeRobovacCard();
  await open(MATCH);
  const tm = part().textContent;
  check("setup-german", tm.includes("Laundry und Pantry sind auf dem Saugroboter ein Raum.") && tm.includes("Room 3 und Room 2 liegen alle in deinem Raum Living Room:"), tm);
  RC.closeRobovacCard();
  await open(setup({ working: true, has_rooms: false }));
  check("setup-german", part().textContent.includes("Der Saugroboter hat eine funktionierende Karte, hat sie aber nicht gespeichert")
    && part().textContent.includes("Benennen geht noch nicht"), part().textContent);
  RC.closeRobovacCard();
  await open(MAPPING);
  check("setup-german", part().textContent.includes("Kartiert dieses Stockwerk: 24 m² bisher · Akku 61 % · 7 Minuten bisher"), part().textContent);
  RC.closeRobovacCard();
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await open((msg) => (msg.rooms ? { ...SAVED, map_check: "map_changed" } : noRooms(SAVED)));
  await press(btn("Erneut kartieren"));
  check("setup-german", asked && asked.startsWith("Dieses Stockwerk erneut kartieren?") && part().textContent.includes("Die Karte des Saugroboters hat sich verschoben"), [asked, part().textContent]);
  globalThis.confirm = () => true;
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["robot", "robot2", "aboard2"]);
}

// One saved map per floor (the owner, 2026-11-30): its saved map lined up and its backup on the robot, Back up now;
// Map again over it asked with its backup and the line-up from its dock.
const COPIES = [{ index: 2, date: "2026-11-30 17:55", type: "Edited Map" }, { index: 1, date: "2026-11-30 17:44", type: "Original Map" }];
const KEPT = setup({ map: "saved", map_count: 1, names: NAMES, linked_map: { id: "10", name: "Map 1" },
  backup: { at: "2026-11-30 17:55", map_id: "10", index: 2, type: "Edited Map" }, recovery: COPIES });
{
  const { hass, toasts } = await open(KEPT);
  const text = part().textContent;
  check("setup-kept", text.includes("✓ The robovac has saved its map.") && text.includes("✓ Map 1 is the robovac's saved map, lined up with this floor.")
    && text.includes("Backed up on the robovac: 2026-11-30 17:55") && !text.includes("Restore") && btn("Back up now") && btn("Map again"), text);
  await press(btn("Back up now"));
  const c = controls(hass);
  check("setup-kept", c.length === 1 && c[0].action === "backup" && Object.keys(c[0]).join() === "type,action", c);
  check("setup-kept", toasts.some(([m, bad]) => !bad && m === "Backed up on the robovac."), toasts);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(btn("Map again"));
  check("setup-kept", asked && asked.startsWith("Map this floor again?") && asked.includes("Its saved map is backed up on the robovac (2026-11-30 17:55) and can be restored from this card.")
    && asked.includes("While it maps, PadSpan lines the new map up from its dock and keeps your rooms.") && controls(hass).length === 1, asked);
  globalThis.confirm = () => true;
  RC.closeRobovacCard();
  // Not backed up yet: said, and Map again says so too.
  await open(setup({ backup: null }, KEPT));
  check("setup-kept", part().textContent.includes("Not backed up yet") && btn("Back up now"), part().textContent);
  asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(btn("Map again"));
  check("setup-kept", asked && asked.includes("Its saved map is not backed up yet: back it up first"), asked);
  globalThis.confirm = () => true;
  RC.closeRobovacCard();
  // A saved map that is not the link's (none lined up): none of this.
  await open(SAVED);
  check("setup-kept", !btn("Back up now") && !part().textContent.includes("Backed up") && !part().textContent.includes("Not backed up"), part().textContent);
  RC.closeRobovacCard();
  // Its words in German.
  await I.useLanguage({ language: "de" }, ["robot", "robot2", "aboard2"]);
  await open(KEPT);
  check("setup-kept", btn("Jetzt sichern") && part().textContent.includes("Auf dem Saugroboter gesichert: 2026-11-30 17:55")
    && part().textContent.includes("Map 1 ist die gespeicherte Karte des Saugroboters"), part().textContent);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["robot", "robot2", "aboard2"]);
}

// The robot showing another map: said, its saved map restored from its newest copy first (asked), lining a new one up
// again second; no copy: said, the line-up alone. Its map check saying it moved does the same.
{
  const DIFF = setup({ map_differs: true, lineup: { state: "needed", relink: true, suggestion: null, auto: null } }, KEPT);
  const { hass, toasts } = await open(DIFF);
  const text = part().textContent;
  const b = btn("Restore Map 1 from its copy of 2026-11-30 17:55");
  check("setup-differs", b && text.includes("The robovac shows a different map from the one lined up with this floor") && !btn("Back up now")
    && text.indexOf("Restore Map 1") < text.indexOf("Or line the robovac's map up with your floor again"), text);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(b);
  check("setup-differs", asked && asked.startsWith("Restore Map 1 on the robovac from its copy of 2026-11-30 17:55?") && controls(hass).length === 0, asked);
  globalThis.confirm = () => true;
  await press(btn("Restore Map 1 from its copy of 2026-11-30 17:55"));
  const c = controls(hass);
  check("setup-differs", c.length === 1 && c[0].action === "restore" && c[0].index === 2 && Object.keys(c[0]).join() === "type,action,index", c);
  check("setup-differs", toasts.some(([m, bad]) => !bad && m.startsWith("Restoring the map on the robovac")), toasts);
  RC.closeRobovacCard();
  // Refused (the robot left its dock meanwhile): the robot's words.
  const r = await open(DIFF, { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal("robot_busy", "x") : null) });
  await press(btn("Restore Map 1 from its copy of 2026-11-30 17:55"));
  check("setup-differs", r.toasts.some(([m, bad]) => bad && m.startsWith("The robovac is busy")), r.toasts);
  RC.closeRobovacCard();
  await open(setup({ map_differs: true, recovery: [] }, KEPT));
  check("setup-differs", !all(sheet(), "button").some(x => x.textContent.startsWith("Restore"))
    && part().textContent.includes("The robovac holds no copy of the map lined up with this floor"), part().textContent);
  RC.closeRobovacCard();
  await open((msg) => (msg.rooms ? { ...KEPT, map_check: "map_changed" } : noRooms(KEPT)));
  check("setup-differs", btn("Restore Map 1 from its copy of 2026-11-30 17:55") && !btn("Back up now"), part().textContent);
  RC.closeRobovacCard();
}

// A line-up PadSpan made from its dock while it mapped: said, with the way to a closer fit.
{
  await open(setup({ anchored: { at: "2026-11-30T18:00:00+00:00", turn_deg: 89.0, from_robot_map_id: "10" } }, KEPT));
  check("setup-anchored", part().textContent.includes("PadSpan lined the robovac's new map up from its dock while it mapped (turned 89°). Check it in Mapping → Re-fit for a closer fit."), part().textContent);
  RC.closeRobovacCard();
  await open(KEPT);
  check("setup-anchored", !part().textContent.includes("lined the robovac's new map up"), part().textContent);
  RC.closeRobovacCard();
}

// The guided line-up (driver.setup.lineup, robot_lineup.py; the owner, 2026-11-30): it waits for the saved map;
// Line it up, linked at once when sure, said; a fit PadSpan isn't sure of drawn over your rooms with Link it; an
// automatic one undone; no rooms drawn yet: the floor made from the robot's map; and the refusals in its words.
const lineupOf = (lu, over = {}, top = {}) => setup({ map: "saved", map_count: 1, names: NAMES, lineup: { relink: false, suggestion: null, auto: null, ...lu }, ...over },
  READY, { link: { ...READY.link, map: false, on: false, kept_rooms: false }, ...top });
const SUGGESTION = { floor_id: "main", score: 0.42, inside: 0.8, why: "weak", matches: [{ segment_id: "1", robot_name: "Room 1", room: "Kitchen" },
  { segment_id: "2", robot_name: "Room 2", room: "" }], outline_m: [[0, 0], [4, 0], [4, 3], [0, 3]], dock_m: [0.5, 0.5],
  rooms: { Kitchen: { type: "poly", floor_id: "main", points_m: [[0, 0], [4, 0], [4, 3], [0, 3]] } } };
{
  // Not saved yet: the step waits for the saved map, no button; Map this floor is the next thing.
  await open(READY);
  let text = part().textContent;
  check("setup-lineup", text.includes("This waits for the robovac's saved map (step 1). A map it hasn't saved is made again on every run")
    && !btn("Line it up with your floor") && text.includes("Next: Map this floor") && text.includes("→ 1. Map this floor"), text);
  RC.closeRobovacCard();
  await open(setup({ can_map: "not_supported" }));
  check("setup-lineup", part().textContent.includes("This waits for the robovac's saved map: map the floor in its own app, then line it up here."), part().textContent);
  RC.closeRobovacCard();
  // Saved, no link from it: Line it up is the next thing; pressed, it says what PadSpan did.
  const { hass, toasts } = await open(lineupOf({ state: "needed" }), { answer: (m) => (m.action === "lineup" ? { done: { done: "linked", why: null } } : null) });
  text = part().textContent;
  check("setup-lineup", text.includes("Next: Line it up with your floor") && text.includes("✓ 1. Map this floor") && text.includes("→ 2. Line it up with your floor")
    && btn("Line it up with your floor") && all(part(), "a").some(x => x.textContent.startsWith("Or line it up by hand")), text);
  await press(btn("Line it up with your floor"));
  const c = controls(hass);
  check("setup-lineup", c.length === 1 && Object.keys(c[0]).join() === "type,action" && c[0].action === "lineup", c);
  check("setup-lineup", toasts.some(([m, bad]) => !bad && m === "Lined up with your floor and linked. Undo it here if it isn't right."), toasts);
  RC.closeRobovacCard();
  const nf = await open(lineupOf({ state: "needed" }), { answer: (m) => (m.action === "lineup" ? { done: { done: "suggested", why: "no_fit" } } : null) });
  await press(btn("Line it up with your floor"));
  check("setup-lineup", nf.toasts.some(([m]) => m.startsWith("PadSpan found no clear place for the robovac's map on your floors")), nf.toasts);
  RC.closeRobovacCard();
  const rf = await open(lineupOf({ state: "needed" }), { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal("map_not_saved", "x") : null) });
  await press(btn("Line it up with your floor"));
  check("setup-lineup", rf.toasts.some(([m, bad]) => bad && m === "The robovac has no saved map yet: let a mapping run end on its dock, then line it up."), rf.toasts);
  RC.closeRobovacCard();
  // Not sure: why, how well, the drawing, where its rooms land, Link it.
  const sg = await open(lineupOf({ state: "suggested", suggestion: SUGGESTION }));
  text = part().textContent;
  const pic = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-robovac") === "lineup-map");
  check("setup-lineup", text.includes("PadSpan isn't sure enough of this fit to link it by itself") && text.includes("Suggested fit: score 42 %, with 80 % of the floor it reached inside your rooms.")
    && text.includes("Room 1 → Kitchen") && text.includes("Room 2 → (between rooms)") && pic && String(pic.innerHTML).includes("<polygon") && String(pic.innerHTML).includes("Kitchen"), text);
  await press(btn("Link it"));
  check("setup-lineup", controls(sg.hass).length === 1 && controls(sg.hass)[0].action === "link", controls(sg.hass));
  RC.closeRobovacCard();
  await open(lineupOf({ state: "suggested", suggestion: { ...SUGGESTION, why: "unclear" } }));
  check("setup-lineup", part().textContent.includes("Another floor fits nearly as well"), part().textContent);
  RC.closeRobovacCard();
  // Linked by itself: said, with Undo (asked first).
  const au = await open(lineupOf({ state: "linked", auto: { at: "2026-12-01T09:00:00+00:00", floor_id: "main", score: 0.94, inside: 0.98 } }, {}, { link: READY.link }));
  text = part().textContent;
  check("setup-lineup", text.includes("PadSpan lined it up by itself (score 94 %).") && text.includes("✓ 2. Line it up with your floor") && btn("Undo"), text);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(btn("Undo"));
  check("setup-lineup", asked && asked.startsWith("Undo the line-up PadSpan made by itself?") && controls(au.hass).length === 0, asked);
  globalThis.confirm = () => true;
  await press(btn("Undo"));
  check("setup-lineup", controls(au.hass).length === 1 && controls(au.hass)[0].action === "undo" && au.toasts.some(([m]) => m === "Line-up undone."), au.toasts);
  RC.closeRobovacCard();
  // No rooms drawn: the floor made from its map (asked), on Home Assistant's one floor; a plan already there: the way
  // to draw rooms.
  const mf = await open(lineupOf({ state: "make_floor", floors: [{ id: "ground", name: "Ground floor" }] }));
  check("setup-lineup", !all(part(), "select").some(s => s.getAttribute("data-robovac") === "setup-floor"), part().textContent);
  await press(btn("Make this floor from the robovac's map"));
  check("setup-lineup", controls(mf.hass).length === 1 && JSON.stringify(controls(mf.hass)[0]) === JSON.stringify(
    { type: "padspan_ha/robot_setup", action: "make_floor", floor_id: "ground" }), controls(mf.hass));
  RC.closeRobovacCard();
  // Several floors with no plan: which one is asked first; nothing goes until one is picked.
  const mf2 = await open(lineupOf({ state: "make_floor", floors: [{ id: "ground", name: "Ground floor" }, { id: "upstairs", name: "Upstairs" }] }));
  const fsel = all(part(), "select").find(s => s.getAttribute("data-robovac") === "setup-floor");
  check("setup-lineup", fsel && fsel.children.map(o => o.textContent).join("|") === "Which floor is it?|Ground floor|Upstairs"
    && btn("Make this floor from the robovac's map").disabled === true, fsel && fsel.children.map(o => o.textContent));
  await press(btn("Make this floor from the robovac's map"));
  check("setup-lineup", controls(mf2.hass).length === 0, controls(mf2.hass));
  pick(fsel, "upstairs");
  await press(btn("Make this floor from the robovac's map"));
  check("setup-lineup", controls(mf2.hass).length === 1 && controls(mf2.hass)[0].floor_id === "upstairs", controls(mf2.hass));
  RC.closeRobovacCard();
  // Refused while the robot cleans: in the line-up's words.
  const bz = await open(lineupOf({ state: "needed" }), { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal("robot_busy", "x") : null) });
  await press(btn("Line it up with your floor"));
  check("setup-lineup", bz.toasts.some(([m, bad]) => bad && m === "The robovac is mapping, cleaning or finishing a clean: line it up once it is back on its dock."), bz.toasts);
  RC.closeRobovacCard();
  await open(lineupOf({ state: "suggested", suggestion: { ...SUGGESTION, why: "floor_empty" } }));
  check("setup-lineup", part().textContent.includes("Some of your floors have no rooms drawn yet"), part().textContent);
  RC.closeRobovacCard();
  await open(lineupOf({ state: "no_rooms" }));
  const d = all(part(), "a").find(x => x.textContent.startsWith("Draw your rooms first"));
  check("setup-lineup", d && d.href === "/padspan-ha?view=maps&tab=rooms" && !btn("Line it up with your floor"), part().textContent);
  RC.closeRobovacCard();
  // While it maps: the step waits.
  await open(setup({ mapping: MAPPING.driver.setup.mapping, can_map: "robot_busy", map: "saved", map_count: 1, lineup: { state: "wait_saved", relink: true, suggestion: null, auto: null } }));
  check("setup-lineup", part().textContent.includes("It is lined up with your floor once its map is saved on its dock."), part().textContent);
  RC.closeRobovacCard();
}

// The Beacon readings step, only where the program can run on the robot: its switch and what it costs. The program's
// block as vacuum_robot_status sends it (robot_beacon.status_block), off.
const BEACON_OFF = { on: false, can: true, why: null, outside: false, mop: false, bypass: { on: false, next: false }, off_why: null,
  f1: null, reading: null, stuck: null, outing: null, last: null, held: [], counts: { pauses: 0, survey_visited: 0, survey_total: 0,
    docks: 0, stills: 0 }, rev: 0, since: null };
{
  const BEACON = BEACON_OFF;
  const { hass } = await open(setup({}, READY, { beacon: BEACON }));
  const text = part().textContent;
  check("setup-beacon", text.includes("5. Beacon readings") && text.includes("6. Cleaning presets") && text.includes("at most 30 % added to a clean") && btn("Turn on"), text);
  await press(btn("Turn on"));
  const b = hass.sent.filter(m => m.type === "padspan_ha/robot_beacon_set");
  check("setup-beacon", b.length === 1 && JSON.stringify(b[0]) === JSON.stringify({ type: "padspan_ha/robot_beacon_set", on: true }), b);
  RC.closeRobovacCard();
  await open(setup({}, READY, { beacon: { ...BEACON, can: false } }));
  check("setup-beacon", !part().textContent.includes("Beacon readings") && part().textContent.includes("5. Cleaning presets"), part().textContent);
  RC.closeRobovacCard();
}

// Every step done: said, each with its ✓ (its rooms named as matched, backed up, the program on).
{
  const DONE = setup({ map: "saved", map_count: 1, names: NAMES.map(g => ({ ...g, robot_name: g.room || g.robot_name })),
    linked_map: { id: "10", name: "Map 1" }, backup: { at: "2026-11-30 17:55", map_id: "10", index: 2, type: "Edited Map" } },
  READY, { beacon: { ...BEACON_OFF, on: true } });
  await open((msg) => (msg.rooms ? { ...DONE, map_check: null } : noRooms(DONE)));
  await flush(1);
  const text = part().textContent;
  check("setup-steps", text.includes("✓ Set up is done.") && text.includes("✓ 2. Line it up with your floor") && text.includes("✓ 3. Name the rooms from your floor plan")
    && text.includes("✓ 4. Back up its map") && text.includes("✓ 5. Beacon readings") && !text.includes("Next:"), text);
  RC.closeRobovacCard();
  // Not backed up yet: that is the next thing.
  const NB = setup({ backup: null }, DONE);
  await open((msg) => (msg.rooms ? { ...NB, map_check: null } : noRooms(NB)));
  check("setup-steps", part().textContent.includes("Next: Back up its map") && part().textContent.includes("→ 4. Back up its map"), part().textContent);
  RC.closeRobovacCard();
  // In German.
  await I.useLanguage({ language: "de" }, ["robot", "robot2", "aboard2"]);
  await open(lineupOf({ state: "needed" }));
  check("setup-steps", part().textContent.includes("Als Nächstes: An deinem Stockwerk ausrichten") && btn("An deinem Stockwerk ausrichten")
    && part().textContent.includes("3. Die Räume nach deinem Grundriss benennen"), part().textContent);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["robot", "robot2", "aboard2"]);
}

// A robot running Valetudo at its address (brief 2026-12-05 item 2): its own Set up from the status's top-level setup
// block (robot_valetudo_names.setup_block; no driver block there): its map lined up, then its rooms named from your
// floor plan with the same list, split and joined only where its Valetudo can, how to undo said before anything is
// pressed and in the question (Valetudo keeps no backup), the same command; then the presets.
const REST_NAMES = [
  { segment_id: "1", robot_name: "Kitchen", room: "Dining", case: "split", rooms: ["Dining", "Kitchen"], group: [], wall: true, merge: false, merge_order: [] },
  { segment_id: "2", robot_name: "Hall", room: "Hall", case: "several", rooms: ["Hall"], group: ["2", "5"], wall: false, merge: true, merge_order: ["2", "5"] },
  { segment_id: "5", robot_name: "Room 5", room: "Hall", case: "several", rooms: ["Hall"], group: ["2", "5"], wall: false, merge: true, merge_order: ["2", "5"] },
  { segment_id: "3", robot_name: "Room 3", room: "", case: "none", rooms: [], group: [], wall: false, merge: false, merge_order: [] },
];
const CAN = { split: true, join: true, rename: true };
const restOf = (su, top = {}) => ({ ...FIX("status_rest"), ...top, setup: su });
// The card's reads: with the rooms, the block with its rooms matched; without, the block alone (setup_block).
const restReads = (can, names = REST_NAMES, top = {}) => (msg) => (msg.rooms ? restOf({ can, names, names_from: names.length ? "map" : null }, top)
  : noRooms(restOf({ can }, top)));
const UNDO = "Valetudo keeps no backup of the robovac's map. To undo a split, join the two rooms again in Valetudo; to undo a join, split the room there again. A name can be changed back there too.";
{
  const { hass, toasts } = await open(restReads(CAN));
  let text = part() ? part().textContent : "";
  check("rest-setup", text.includes("Set up") && text.includes("Next: Name the rooms from your floor plan") && text.includes("✓ 1. Line it up with your floor")
    && text.includes("✓ The robovac's map is lined up with this floor.") && text.includes("→ 2. Name the rooms from your floor plan")
    && text.includes("3. Cleaning presets") && !text.includes("Map this floor") && !text.includes("Back up") && !text.includes("backed up on the robovac"), text);
  // Said before anything is pressed, after the list: no backup, and how to undo.
  check("rest-setup", text.includes(UNDO) && text.indexOf("Each of the robovac's rooms gets the room") < text.indexOf(UNDO), text);
  const row1 = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-segment") === "1");
  const [how1] = row1 ? all(row1, "select") : [];
  check("rest-setup", how1 && how1.value === "split" && how1.children.map(o => o.textContent).join("|") === "Split it along your wall into Dining and Kitchen|Keep it one room", how1 && how1.children.map(o => o.textContent));
  const grp = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-group") === "2,5");
  const g = grp && all(grp, "select")[0];
  check("rest-setup", g && g.children.map(o => o.textContent).join("|") === "Name them Hall and Hall 2|Merge them into one Hall", g && g.children.map(o => o.textContent));
  pick(g, "merge");
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return false; };
  await press(btn("Name them on the robovac"));
  check("rest-setup", asked && asked.includes("Dining and Kitchen are one room on the robovac: split it along your wall?")
    && asked.includes("Hall and Room 5 are all your Hall on the robovac: merge them into one?") && asked.endsWith(UNDO) && controls(hass).length === 0, asked);
  globalThis.confirm = () => true;
  await press(btn("Name them on the robovac"));
  const c = controls(hass);
  check("rest-setup", c.length === 1 && JSON.stringify(c[0]) === JSON.stringify({ type: "padspan_ha/robot_setup", action: "names",
    names: [], splits: ["1"], merges: [["2", "5"]] }), c);
  check("rest-setup", toasts.some(([m, bad]) => !bad && m === "Named 3 rooms on the robovac"), toasts);
  // Its rooms are read again before the list is drawn again (their ids and names changed on the robot).
  text = part().textContent;
  check("rest-setup", text.includes("Checking the robovac's map against your floor…") && !btn("Name them on the robovac"), text);
  await flush(1);
  check("rest-setup", reads(hass)[reads(hass).length - 1].rooms === true && !!btn("Name them on the robovac"), reads(hass));
  check("rest-setup", !hass.sent.some(m => m.type === "padspan_ha/vacuum_robot_control"), hass.sent);
  RC.closeRobovacCard();
  // Its rooms already named as matched, nothing to split or join: done.
  const DONE = [{ ...REST_NAMES[3], robot_name: "Pantry", room: "Pantry", case: "one", rooms: ["Pantry"] }];
  await open(restReads(CAN, DONE));
  check("rest-setup", part().textContent.includes("✓ Set up is done.") && part().textContent.includes("✓ 2. Name the rooms from your floor plan"), part().textContent);
  RC.closeRobovacCard();
}

// Only what its Valetudo can: renaming alone, no split and no join offered, and the undo is about names only.
{
  const { hass } = await open(restReads({ split: false, join: false, rename: true }));
  const text = part().textContent;
  const row1 = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-segment") === "1");
  check("rest-gated", row1 && all(row1, "select").length === 1 && all(row1, "select")[0].disabled === false
    && text.includes("It covers Dining and Kitchen, and this robovac can't split rooms from PadSpan, so it gets the larger one's name.")
    && !text.includes("Split it along your wall"), text);
  const grp = all(part(), "div").find(d => d.getAttribute && d.getAttribute("data-group") === "2,5");
  check("rest-gated", grp && all(grp, "select")[0].children.map(o => o.textContent).join("|") === "Name them Hall and Hall 2"
    && !text.includes("Merge them") && !text.includes("so it can't merge them"), text);
  check("rest-gated", text.includes("Valetudo keeps no backup of the robovac's map. A name can be changed back in Valetudo.") && !text.includes(UNDO), text);
  let asked = null;
  globalThis.confirm = (q) => { asked = q; return true; };
  await press(btn("Name them on the robovac"));
  const c = controls(hass);
  check("rest-gated", c.length === 1 && JSON.stringify(c[0]) === JSON.stringify({ type: "padspan_ha/robot_setup", action: "names",
    names: [{ segment_id: "1", name: "Dining" }, { segment_id: "5", name: "Hall 2" }] }) && asked === "Then name 2 rooms on the robovac.", [c, asked]);
  RC.closeRobovacCard();
  // No setup block (its Valetudo can't rename rooms, or its capabilities aren't read yet): no Set up (setup-absent).
  await open(noRooms(FIX("status_rest")));
  check("rest-gated", !part(), sheet().textContent);
  RC.closeRobovacCard();
}

// Its map not lined up, or moved since: the line-up first, and no list.
{
  await open(restReads(CAN, REST_NAMES, { link: { ...FIX("status_rest").link, map: false, valetudo: false } }));
  let text = part().textContent;
  const a = all(part(), "a").find(x => x.textContent.startsWith("First line the robovac's map up with your floor"));
  check("rest-moved", a && a.href === "/padspan-ha?view=maps&tab=rooms" && text.includes("Its rooms are named once its map is lined up with your floor (step 1).")
    && text.includes("Next: Line it up with your floor") && !all(part(), "select").length && !btn("Name them on the robovac"), text);
  RC.closeRobovacCard();
  await open((msg) => (msg.rooms ? { ...restOf({ can: CAN, names: [], names_from: null }), map_check: "map_changed" } : noRooms(restOf({ can: CAN }))));
  text = part().textContent;
  check("rest-moved", text.includes("The robovac's map has moved since it was lined up with your floor (or PadSpan can't tell)")
    && !all(part(), "select").length && !btn("Name them on the robovac") && !text.includes("✓ The robovac's map is lined up"), text);
  RC.closeRobovacCard();
  // Read, with no rooms of its own on its map.
  await open(restReads(CAN, []));
  check("rest-moved", part().textContent.includes("The robovac's map has no rooms of its own yet, so there is nothing to name") && !btn("Name them on the robovac"), part().textContent);
  RC.closeRobovacCard();
}

// The block came after its rooms did (its Valetudo's capabilities read by the Atlas card meanwhile): its rooms are
// read again, and the list comes with them.
{
  let first = true;
  const { hass } = await open((msg) => {
    if (msg.rooms && first) { first = false; return FIX("status_rest"); }
    return msg.rooms ? restOf({ can: CAN, names: REST_NAMES, names_from: "map" }) : noRooms(restOf({ can: CAN }));
  });
  check("rest-later", !part(), sheet().textContent);
  await flush(1);
  check("rest-later", part() && part().textContent.includes("Checking the robovac's map against your floor…"), part() && part().textContent);
  await flush(1);
  check("rest-later", reads(hass).map(m => !!m.rooms).join() === "true,false,true" && !!btn("Name them on the robovac"), reads(hass));
  RC.closeRobovacCard();
}

// What the robot refused, in plain words (robot_valetudo_names.refused_as's codes, robovac_works.js REFUSED_MORE).
{
  for (const [code, words] of [
    ["not_adjacent", "Those rooms don't touch on the robovac's map, so it can't merge them."],
    ["split_not_at_wall", "The robovac refused the split: both ends of the line have to meet the walls around that room. Split it in Valetudo instead."],
    ["split_too_small", "The robovac refused the split: one of the two parts would be too small."],
    ["map_edit_failed", "The robovac refused that change to its map. Make it in Valetudo instead."],
    ["robot_busy", "The robovac is busy (cleaning, paused or on its way home): let it finish or dock it first."],
    ["not_supported", "This robovac's rooms can't be renamed from PadSpan."]]) {
    const { toasts } = await open(restReads(CAN), { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal(code, "x") : null) });
    globalThis.confirm = () => true;
    await press(btn("Name them on the robovac"));
    check("rest-refused", toasts.some(([m, bad]) => bad && m === words), [code, toasts]);
    RC.closeRobovacCard();
  }
}

// In German, and never on a wall.
{
  await I.useLanguage({ language: "de" }, ["robot", "robot2", "aboard2"]);
  await open(restReads(CAN));
  const text = part().textContent;
  check("rest-german", text.includes("Einrichten") && text.includes("Die Karte des Saugroboters ist an diesem Stockwerk ausgerichtet.")
    && text.includes("Valetudo legt keine Sicherung der Karte des Saugroboters an.") && !text.includes("Valetudo keeps no backup"), text);
  RC.closeRobovacCard();
  const { toasts } = await open(restReads(CAN), { refuse: (m) => (m.type === "padspan_ha/robot_setup" ? refusal("not_adjacent", "x") : null) });
  await press(btn("Auf dem Saugroboter benennen"));
  check("rest-german", toasts.some(([m, bad]) => bad && m === "Diese Räume berühren sich auf der Karte des Saugroboters nicht, deshalb kann er sie nicht zusammenlegen."), toasts);
  RC.closeRobovacCard();
  await I.useLanguage({ language: "en" }, ["robot", "robot2", "aboard2"]);
  await open(restReads(CAN), { kiosk: true });
  check("rest-german", !part(), sheet().textContent);
  RC.closeRobovacCard();
}

console.log(JSON.stringify({ cases, failures }));
