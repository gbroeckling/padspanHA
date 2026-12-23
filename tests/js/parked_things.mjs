// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The parked things list (views/parked_things.js, 2026-12-22), RUN rather than read: the chosen things with Remove,
// the suggestions with Add, any other of the house's devices from a select, each saving the whole parked_things map.
// The pytest wrapper is in tests/test_parked_outside.py.
//
// Run:  node tests/js/parked_things.mjs <repo-root>
import { pathToFileURL } from "node:url";
const ROOT = process.argv[2];
const { install, flush } = await import(pathToFileURL(ROOT + "/tests/js/dom_shim.mjs").href);
install(globalThis);
const PK = await import(pathToFileURL(ROOT + "/custom_components/padspan_ha/www/padspan-ha/views/parked_things.js").href);

const settle = async () => { for (let i = 0; i < 10; i++) await flush(); };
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
const tag = (n) => (n.tagName || "").toUpperCase();
const button = (box, word, near) => all(box).filter(n => tag(n) === "BUTTON" && text(n) === word)
  .find(b => !near || text(b.parentNode || b.parentElement || {}).includes(near));

const things = [
  { key: "car", padspan_id: "ps_00000000000a", name: "Car", chosen: false, suggested: true, outside: true },
  { key: "keys", padspan_id: "", name: "Keys", chosen: true, suggested: false, outside: false },
  { key: "bike", padspan_id: "ps_00000000000b", name: "Bike", chosen: false, suggested: false, outside: false },
];
const asked = [];
const ws = async (m) => { asked.push(m.type); return { things }; };
const saved = [];
const save = async (p) => { saved.push(p); };

const box = PK.parkedList(el, ws, { parked_things: { keys: "" } }, save);
await settle();
check("asks_the_list", asked.join() === "padspan_ha/parked_things", asked);
check("shows_the_chosen", text(box).includes("Your parked things") && text(box).includes("Keys"), text(box));
check("suggests_with_add", text(box).includes("These look like parked things") && text(box).includes("Car (outside now)"), text(box));
const sel = all(box).find(n => tag(n) === "SELECT");
const opts = sel ? all(sel).filter(n => tag(n) === "OPTION").map(n => n.getAttribute("value")) : [];
check("others_in_a_select", opts.join() === ",bike", opts);

button(box, "Add", "Car").dispatchEvent(new Event("click"));
await settle();
check("add_saves_the_whole_map", JSON.stringify(saved[0]) === JSON.stringify({ parked_things: { keys: "", car: "ps_00000000000a" } }), saved);
check("added_is_chosen_now", !text(box).includes("These look like parked things"), text(box));

button(box, "Remove", "Keys").dispatchEvent(new Event("click"));
await settle();
check("remove_takes_it_off", JSON.stringify(saved[1]) === JSON.stringify({ parked_things: { car: "ps_00000000000a" } }), saved);

const sel2 = all(box).find(n => tag(n) === "SELECT");
sel2.value = "bike";
const goBtn = all(sel2.parentNode || sel2.parentElement).find(n => tag(n) === "BUTTON");
goBtn.dispatchEvent(new Event("click"));
await settle();
check("another_device_added", JSON.stringify(saved[2]) === JSON.stringify({ parked_things: { car: "ps_00000000000a", bike: "ps_00000000000b" } }), saved);

const empty = PK.parkedList(el, async () => ({ things: [] }), {}, save);
await settle();
check("none_chosen_says_nothing_moves", text(empty).includes("None chosen yet") && text(empty).includes("nothing is shown as Outside"), text(empty));
const broken = PK.parkedList(el, async () => { throw new Error("no"); }, {}, save);
await settle();
check("a_failed_read_says_so", text(broken).includes("could not be read"), text(broken));
console.log(JSON.stringify(results));
