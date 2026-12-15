// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview's location line (views/location_health.js), run:
//
//   who      an administrator, in Advanced or Development, on the live house; not Basic, a wall, a kiosk, the sample
//            house or anyone else, who send no question at all
//   quiet    hidden until an answer has something to say: all well, too few checks, an older backend's error
//   words    the robovac's week, the spots', without a room share; each finding
//   one      one button at most, to its place: the Cleanup card, the guided calibration, Layout
//   hide     ✕ takes it away for 7 days, then it may come back
//   once     the Overview drawn again within ten minutes asks nothing, and shows the answer at once
//
// usage: location_health.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: location_health.mjs <www/padspan-ha dir>"); process.exit(2); }
const realTimeout = globalThis.setTimeout;        // the shim's own never fires
install(globalThis);
const kept = new Map();
globalThis.localStorage = { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };

const V = await import(pathToFileURL(join(WWW, "views", "location_health.js")).href);

const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

function el(tag, attrs = {}, children = []){
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "style") n.style.cssText = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c !== null && c !== undefined) n.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
  }
  return n;
}
const WEEK = { source: "robovac", checks: 212, floor_pc: 94, room_pc: 81, well: false };
function host(answer, over = {}) {
  const sent = [], went = [], counted = [];
  const ctx = {
    hass: { user: { is_admin: true } },
    state: { complexity: "advanced", dataMode: "live", view: "overview", maps: { list: [{ id: "m1" }] }, ...over },
    helpers: { el },
    actions: {
      callWS: async (m) => { sent.push(m.type); if (answer instanceof Error) throw answer; return answer; },
      showView: (v) => went.push(v), canOpen: () => true,
      telemetryEvent: (n) => counted.push(n), telemetryOnce: (n) => { if (!counted.includes(n)) counted.push(n); },
    },
  };
  return { ctx, sent, went, counted };
}
const settle = async () => { for (let i = 0; i < 8; i++) { await flush(); await new Promise(r => realTimeout(r, 5)); } };
const find = (n, key) => {
  const out = [];
  const walk = (x) => { if (x.getAttribute && x.getAttribute("data-location-health") === key) out.push(x); (x.children || []).forEach(walk); };
  walk(n);
  return out;
};
const text = (n) => String(n.textContent || "");
async function line(answer, over) { const h = host(answer, over); const n = V.locationHealthLine(h.ctx); await settle(); return { ...h, n }; }

// who
for (const [name, over, admin] of [["basic", { complexity: "basic" }, true], ["kiosk", { kioskMode: true }, true], ["wall", { _ovWall: true }, true],
  ["sample", { dataMode: "sample" }, true], ["not an administrator", {}, false]]) {
  const h = host({ week: WEEK, action: null }, over);
  h.ctx.hass.user.is_admin = admin;
  check(`who:${name}`, V.locationHealthLine(h.ctx) === null && h.sent.length === 0, h.sent);
}
for (const mode of ["advanced", "development"]) {
  const a = await line({ week: WEEK, action: null }, { complexity: mode });
  check(`who:${mode}`, a.n && a.n.style.display === "flex" && a.sent.join() === "padspan_ha/location_health", a.sent);
}

// quiet
for (const [name, answer] of [["well", { week: { ...WEEK, well: true }, action: null }], ["too few", { week: null, action: null }],
  ["an older backend", new Error("unknown_command")], ["nothing", null]]) {
  const a = await line(answer);
  check(`quiet:${name}: nothing counted`, a.counted.length === 0, a.counted);
  check(`quiet:${name}`, a.n && a.n.style.display === "none" && !text(a.n), text(a.n || {}));
}

// words
check("words:robovac", V.weekWords(WEEK) === "Location checks: right floor 94 %, right room 81 %, 212 checks this week", V.weekWords(WEEK));
check("words:no room", V.weekWords({ ...WEEK, room_pc: null }) === "Location checks: right floor 94 %, 212 checks this week");
check("words:spots", V.weekWords({ ...WEEK, source: "spots", checks: 48 }) === "Location checks on your calibration spots: right floor 94 %, right room 81 %, 48 spots");
check("words:points", V.actionWords({ kind: "points", n: 1 }) === "1 calibration point looks wrong" && V.actionWords({ kind: "points", n: 3 }) === "3 calibration points look wrong");
check("words:room", V.actionWords({ kind: "room", room: "Den", right: 1, there: 6 }) === "Most often wrong in Den: right 1 of 6 times");
check("words:plan", V.actionWords({ kind: "plan", title: "The rooms on Main don’t fit “Plan”" }) === "The rooms on Main don’t fit “Plan”");

// one
{
  const a = await line({ week: WEEK, action: { kind: "points", n: 3, go: { to: "cleanup" } } });
  const b = find(a.n, "go");
  check("one:cleanup button", b.length === 1 && text(b[0]) === "Review them" && text(a.n).includes("3 calibration points look wrong."), text(a.n));
  b[0].click();
  check("one:counted", a.counted.join() === "location_line:shown,location_line:go", a.counted);
  find(a.n, "hide")[0].click();
  check("one:hidden counted", a.counted[2] === "location_line:hidden", a.counted);
  localStorage.removeItem("padspan_location_line_until");
  check("one:cleanup place", a.went.join() === "calibration" && a.ctx.state._calibTabRequest === "model" && a.ctx.state._cleanupAsked === true, a.went);
}
{
  const a = await line({ week: WEEK, action: { kind: "room", room: "<b>Den</b>", right: 1, there: 6, go: { to: "calibrate" } } });
  const b = find(a.n, "go");
  check("one:room button", b.length === 1 && text(b[0]) === "Calibrate" && text(a.n).includes("<b>Den</b>"), text(a.n));
  b[0].click();
  check("one:room place", a.went.join() === "calibration" && a.ctx.state._calibWizard && a.ctx.state._calibWizard.step === 1, a.went);
}
{
  const a = await line({ week: WEEK, action: { kind: "plan", title: "Big", go: { to: "layout", floor_id: "main" } } });
  const b = find(a.n, "go");
  if (b[0]) b[0].click();
  check("one:plan place", b.length === 1 && a.went.join() === "maps" && a.ctx.state.mapsTab === "rooms", a.went);
}
{
  const a = await line({ week: WEEK, action: null });
  check("one:no finding, no button", find(a.n, "go").length === 0 && find(a.n, "hide").length === 1 && text(a.n).includes("212 checks"), text(a.n));
}

// once
{
  const a = await line({ week: WEEK, action: null });
  const again = V.locationHealthLine(a.ctx);
  await settle();
  check("once:drawn again", a.sent.length === 1 && again !== a.n && text(again).includes("94 %") && again.style.display === "flex", a.sent);
  a.ctx.state._locHealth.at -= 11 * 60 * 1000;
  const later = V.locationHealthLine(a.ctx);
  await settle();
  check("once:ten minutes on", a.sent.length === 2 && find(later, "score").length === 1, a.sent);
}

// hide
{
  const a = await line({ week: WEEK, action: null });
  const box = document.createElement("div");
  box.appendChild(a.n);
  find(a.n, "hide")[0].click();
  const until = Number(kept.get("padspan_location_line_until"));
  check("hide:gone", box.children.length === 0 && Math.abs(until - Date.now() - 7 * 86400000) < 60000, until);
  const b = host({ week: WEEK, action: null });
  check("hide:stays away, asks nothing", V.locationHealthLine(b.ctx) === null && b.sent.length === 0);
  kept.set("padspan_location_line_until", String(Date.now() - 1000));
  const c = await line({ week: WEEK, action: null });
  check("hide:back after 7 days", c.n && c.n.style.display === "flex");
}

console.log(JSON.stringify({ cases, failures }));
