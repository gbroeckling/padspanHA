// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The drawn house's shape in positioning (views/house_shape.js, 2026-12-21), RUN rather than read: the three
// Positioning Choices' rows, a device's Height row in its own window (a select of the classes, saving the whole
// device_heights map), and Calibration → Model's words for what the house's own test said.
// The pytest wrapper is tests/test_house_shape_panel.py.
//
// Run:  node tests/js/house_shape.mjs <repo-root>
import { pathToFileURL } from "node:url";
const ROOT = process.argv[2];
const { install, flush } = await import(pathToFileURL(ROOT + "/tests/js/dom_shim.mjs").href);
install(globalThis);
const HS = await import(pathToFileURL(ROOT + "/custom_components/padspan_ha/www/padspan-ha/views/house_shape.js").href);

const results = {};
const check = (name, ok, detail) => { results[name] = { ok: !!ok, detail: ok ? undefined : detail }; };
function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "style") n.setAttribute("style", v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) { if (c == null) continue; n.appendChild(typeof c === "string" ? document.createTextNode(c) : c); }
  return n;
}
const all = (n, out = []) => { for (const c of (n.childNodes || n.children || [])) { out.push(c); all(c, out); } return out; };
const text = (n) => (n.textContent || "").replace(/\s+/g, " ").trim();

const rows = HS.choiceRows();
check("three_rows", rows.length === 3 && rows.map(r => r[0]).join() === "positioning_floor_loss,positioning_heights,positioning_stairs",
      rows.map(r => r[0]));
check("rows_say_off_by_default", rows.every(r => /Off by default\.$/.test(r[2])), rows.map(r => r[2].slice(-30)));
check("robovac_not_robot", rows.every(r => !/\brobot\b/.test(r[1] + r[2])), "");
// The stairs gate runs for floor-level devices only, as its test (the robovac's cleans) measures; the wait as it is
// worked out: the other floor named, and not this one, for three Room Change Delays.
check("stairs_for_floor_level_devices", rows[2][2].includes("For now only floor-level devices such as the robovac's tag")
      && rows[2][2].includes("named the other floor, and not this one, for three Room Change Delays") && !/[Pp]eople|person/.test(rows[2][2]), rows[2][2]);

const saved = [];
const save = async (p) => { saved.push(p); };
const obj = { key: "ibeacon:0a1b:1:2", kind: "ibeacon" };
const row = HS.heightRow(el, obj, { device_heights: { "other": "table" } }, save);
const sel = all(row).find(n => (n.tagName || "").toUpperCase() === "SELECT");
const opts = all(sel).filter(n => (n.tagName || "").toUpperCase() === "OPTION").map(n => n.getAttribute("value"));
check("height_select", sel && opts.join() === ",carried,floor,table,ceiling" && sel.value === "", { opts, v: sel && sel.value });
check("height_note_off", text(row).includes("Positioning Choices"), text(row));
sel.value = "floor";
sel.dispatchEvent(new Event("change"));
await flush();
check("height_saves_whole_map", JSON.stringify(saved[0]) === JSON.stringify({ device_heights: { other: "table", "ibeacon:0a1b:1:2": "floor" } }), saved);
const row2 = HS.heightRow(el, obj, { device_heights: { "ibeacon:0a1b:1:2": "ceiling" }, positioning_heights: true }, save);
const sel2 = all(row2).find(n => (n.tagName || "").toUpperCase() === "SELECT");
sel2.value = "";
sel2.dispatchEvent(new Event("change"));
await flush();
check("height_back_to_default_removes_it", JSON.stringify(saved[1]) === JSON.stringify({ device_heights: {} }), saved[1]);
check("height_note_on", text(row2).includes("own test"), text(row2));
check("no_row_for_a_light", HS.heightRow(el, { key: "light.x", kind: "entity" }, {}, save) === null, "");

const own = (right) => ({ own: { spots: 30, room_spots: 25, rooms_right: right }, robot: { spots: 5 } });
const r = { floor_loss: { use: false, why: "kept", learnt: 2.5, from_fit: true, before: own(10), after: own(11) },
            heights: { use: true, why: "better", with_floor_loss: true, before: own(10), after: own(14) },
            stairs: { use: true, why: "better", polls: 400, cleans: 9, days: 5, before: 300, after: 340, fixed: 52, held: 12 } };
const words = HS.modelLines(r);
check("model_words", words.includes("11 in the right room, 10 without it") && words.includes("not clearly better")
      && words.includes("about 2.5 dB") && words.includes("14 in the right room") && words.includes("on its right floor 340 times with it, 300 without"), words);
// Both sides of the stairs' test and how many cleans and days it rests on.
check("stairs_both_sides", words.includes("in 9 cleans over 5 days") && words.includes("put 52 right and held back 12 that were right")
      && !words.includes("person"), words);
check("heights_judged_with_floor_loss", words.includes("tested together with counting a floor only where there is one"), words);
// A value that is only the prior is not said to be learnt.
const prior = HS.modelLines({ floor_loss: { use: false, why: "kept", learnt: 5, from_fit: false, before: own(10), after: own(10) } });
check("prior_not_learnt", prior.includes("usual 5 dB") && !prior.includes("by your calibration points"), prior);
check("model_words_none", HS.modelLines({}) === "" && HS.modelLines(null) === "", "");
check("model_words_too_few", HS.modelLines({ stairs: { why: "too_few" }, heights: { why: "too_few" } }).includes("too few"), "");
console.log(JSON.stringify(results));
