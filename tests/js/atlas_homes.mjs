// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Atlas regrouped (views/atlas_homes.js, the five homes), run for real under the DOM shim on the sidebar's display
// card (lights_map.js), and the switch that turns it on:
//
//   layout     ?layout=homes|rail|classic is kept by the browser, ?layout=house forgets it; neither: the house's
//   rail       the rail is the four homes with their words; none of the rail layout's buttons or drawers
//   layers     the sets, show only one kind, the lines in their groups; a tick and a set write this screen's list under
//              the same keys; Everyday is what an unchanged screen shows; Back to house defaults forgets them
//   edge       the floor picker (each floor by name with its badge, All floors), − Fit +, Go to ▾ (Whole house, Find
//              active), all through the same presses the rail layout makes
//   screen     What a tap does, Cards and buttons, Layout of the picture, Full screen, Hide the controls, How it works,
//              the doors out the host hands in; hidden, one button brings the controls back
//   scenes     Vacation Mode at the top, the whole-house presets' own bar
//   counts     a home opened and a set picked are counted (atlas_home:<home>, atlas_set:<set>)
//   homes      every line of the per-screen list has one home
//
// usage: atlas_homes.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: atlas_homes.mjs <www/padspan-ha dir>"); process.exit(2); }
install(globalThis);
const kept = new Map();
globalThis.localStorage = { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };
const winL = [];
globalThis.addEventListener = (t, fn) => { winL.push({ t, fn }); };
globalThis.removeEventListener = (t, fn) => { const i = winL.findIndex((l) => l.t === t && l.fn === fn); if (i >= 0) winL.splice(i, 1); };
const proto = Object.getPrototypeOf(document.createElement("div"));
const topOf = (n) => { while (n.parentNode) n = n.parentNode; return n; };
Object.defineProperty(proto, "isConnected", { configurable: true, get() { return topOf(this) === document; } });
proto.getRootNode = function () { return topOf(this); };
if (!document.createElementNS) document.createElementNS = (_ns, tag) => document.createElement(tag);

const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);
const SHOW = await import(pathToFileURL(join(WWW, "views", "live_aboard_show.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; } };

const NOW = Date.UTC(2026, 11, 25, 12);
const S = (state, attributes) => ({ state, attributes, last_changed: new Date(NOW - 3600e3).toISOString(), last_updated: new Date(NOW - 3600e3).toISOString() });
const STATES = {
  "light.kitchen": S("on", { friendly_name: "Kitchen pots", brightness: 200, supported_color_modes: ["brightness"] }),
  "light.office":  S("on", { friendly_name: "Office light", brightness: 120 }),
  "binary_sensor.hall_motion": S("off", { friendly_name: "Hall motion", device_class: "motion" }),
  "sensor.kitchen_temp": S("21.5", { friendly_name: "Kitchen temperature", device_class: "temperature", unit_of_measurement: "°C" }),
};
const AREAS = { "light.kitchen": "Kitchen", "light.office": "Office", "binary_sensor.hall_motion": "Kitchen", "sensor.kitchen_temp": "Kitchen" };
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "main", name: "Main", level: 0 }, { id: "upper", name: "Upper", level: 1 }],
  room_geometry_m: { Kitchen: rect("main", 0, 0, 6, 4), Office: rect("upper", 0, 0, 10, 8) },
  light_positions_m: { "light.kitchen": { x_m: 3, y_m: 2, floor_id: "main" }, "light.office": { x_m: 5, y_m: 4, floor_id: "upper" },
                       "binary_sensor.hall_motion": { x_m: 1, y_m: 1, floor_id: "main" }, "sensor.kitchen_temp": { x_m: 2, y_m: 2, floor_id: "main" } },
};
const L = (() => {
  const all = LM.gatherLights(STATES, AREAS, undefined, "pro", undefined, undefined, undefined, undefined, NOW);
  const byEid = Object.fromEntries(all.map(l => [l.entity_id, l])), byRoom = {};
  for (const l of all) (byRoom[l.area_name] = byRoom[l.area_name] || []).push(l);
  return { byEid, byRoom };
})();
function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    n.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return n;
}
const COUNTED = [], DOORS = [];
const newView = () => ({ floorGap: 150, horizGap: 0, focusIdx: 0, zoom: 1 });
await LM.homesModule();
await (async () => { /* the list module, as the card asks for it */ })();
function card(view, extra = {}) {
  const host = { el, view, floors: MODEL.floors, model: MODEL, byRoom: L.byRoom, hiddenEids: new Set(), lightsByEid: L.byEid, lightsLoading: false,
    tier: "pro", layoutV2: true, displayMode: true, codeChip: true, hitHalo: true, saveView: async () => {}, onHexesBuilt() {},
    screen: { slot: "homes", shownAt: 1 }, layoutHomes: true,
    railActions: [{ icon: "📢", word: "Announce", title: "Announce in a room", onclick() { COUNTED.push("announce-pressed"); } }],
    house3d: { slot: "homes", settings: { atlas_3d_enabled: true }, telemetry: (n) => COUNTED.push(n), admin: true },
    onClassFilter(c) { host.classFilter = c; COUNTED.push(`class:${c}`); }, classFilter: "all", count: (n) => COUNTED.push(n), toast() {},
    onHeatmap(k) { host.heatmap = k; COUNTED.push(`heat:${k}`); }, heatmap: null,
    homesDoors: { settings: () => DOORS.push("settings"), builder: () => DOORS.push("builder"), panel: () => DOORS.push("panel"), refresh: () => DOORS.push("refresh") },
    ...extra };
  const c = LM.buildLightsMapCard(host);
  document.body.appendChild(c);
  return { c, host, all: () => c._all() };
}
const click = (b) => b && b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {}, composedPath: () => [b] });
const byAttr = (root, name, val) => root._all().filter(n => n.attributes && name in n.attributes && (val === undefined || n.attributes[name] === val));
const wordOf = (b) => { const w = b.querySelector(".lv-railword"); return w ? w.textContent : null; };
const pref = () => JSON.parse(localStorage.getItem("padspan_la3d_show_homes") || "{}");
// The list module is fetched by the card (lights_map.js _loadShowList): wait for it.
const settle = async () => { await LM.homesModule(); for (let i = 0; i < 5; i++) await new Promise(r => globalThis._realSetTimeout(r, 5)); };

await tryCase("layout", async () => {
  const st = { m: new Map(), getItem(k) { return this.m.has(k) ? this.m.get(k) : null; }, setItem(k, v) { this.m.set(k, String(v)); }, removeItem(k) { this.m.delete(k); } };
  check("layout", LM.layoutAsked("", st) === null, "nothing asked");
  check("layout", LM.layoutOf(null, { atlas_layout_v2: true }) === "rail" && LM.layoutOf(null, { atlas_layout_v2: false }) === "classic", "the house's, as ever");
  check("layout", LM.layoutOf(null, { atlas_layout_v2: true, atlas_layout_homes: true }) === "homes", "the house's homes");
  // One rule for the two keys (review D-7): Classic chosen is classic, whatever atlas_layout_homes was left at.
  check("layout", LM.layoutOf(null, { atlas_layout_v2: false, atlas_layout_homes: true }) === "classic", "Classic is classic");
  // Mapping → Atlas builder: one choice with the same three as Settings → Atlas; choosing one hands the host that one.
  const picked = [];
  const b = LM.buildLightsMapCard({ el, view: newView(), floors: MODEL.floors, model: MODEL, byRoom: L.byRoom, hiddenEids: new Set(), lightsByEid: L.byEid,
    lightsLoading: false, tier: "pro", layoutV2: true, displayMode: false, saveView: async () => {}, onHexesBuilt() {}, onLayoutV2() {},
    atlasLayout: "homes", onAtlasLayout: (w) => picked.push(w) });
  const sel = b._all().find(n => n.localName === "select" && n.attributes && "data-atlas-layout" in n.attributes);
  check("layout", sel && sel.value === "homes" && sel.children.map(o => [o.getAttribute("value"), o.textContent]).join("|") === "classic,Classic|rail,Icon rail|homes,Regrouped (try it)",
    sel && sel.children.map(o => [o.getAttribute("value"), o.textContent]));
  check("layout", !b._all().some(n => n.localName === "button" && /▦/.test(n.textContent || "")), "no second button for the same choice");
  if (sel) { sel.value = "classic"; sel.dispatchEvent({ type: "change" }); }
  check("layout", picked.join() === "classic", picked);
  check("layout", LM.layoutAsked("?kiosk=1&layout=homes", st) === "homes" && st.getItem(LM.LAYOUT_KEY) === "homes", "asked and kept");
  check("layout", LM.layoutAsked("?kiosk=1", st) === "homes", "kept by the browser");
  check("layout", LM.layoutOf(LM.layoutAsked("", st), { atlas_layout_v2: false }) === "homes", "this screen's over the house's");
  check("layout", LM.layoutAsked("?layout=rail", st) === "rail", "another asked");
  check("layout", LM.layoutAsked("?layout=nonsense", st) === "rail", "a word it does not know: what was kept");
  check("layout", LM.layoutAsked("?layout=house", st) === null && st.getItem(LM.LAYOUT_KEY) === null, "house forgets it");
});

await tryCase("rail", async () => {
  const k = card(newView());
  await settle();
  const rail = byAttr(k.c, "data-homes-rail")[0];
  check("rail", !!rail, "a rail");
  const homes = rail ? rail.children.filter(b => b.getAttribute("data-home")).map(b => [b.getAttribute("data-home"), wordOf(b)]) : [];
  check("rail", JSON.stringify(homes) === JSON.stringify([["layers", "Layers"], ["scenes", "Scenes"], ["announce", "Announce"], ["screen", "This screen"]]), homes);
  check("rail", !k.all().some(n => typeof n.className === "string" && /\blv-drawer\b/.test(n.className)), "no drawers");
  const icons = k.all().filter(n => n.className === "lv-railicon").map(n => n.textContent);
  check("rail", !icons.some(i => ["☰", "★", "⚙", "⋯", "🏠"].includes(i)), icons);
  // No Announce in a house without it.
  const k2 = card(newView(), { railActions: [] });
  const r2 = byAttr(k2.c, "data-homes-rail")[0];
  check("rail", r2 && !r2.children.some(b => b.getAttribute("data-home") === "announce"), "no Announce without Tell");
  // Announce presses the rail's own action.
  click(rail.children.find(b => b.getAttribute("data-home") === "announce"));
  check("rail", COUNTED.includes("announce-pressed") && COUNTED.includes("atlas_home:announce"), COUNTED.slice(-3));
});

await tryCase("layers", async () => {
  localStorage.removeItem("padspan_la3d_show_homes");
  const view = newView(), k = card(view);
  await settle();
  const layersBtn = byAttr(k.c, "data-home", "layers")[0];
  click(layersBtn);
  let panel = byAttr(k.c, "data-homes-panel", "layers")[0];
  check("layers", !!panel && view.homes === "layers", "Layers opens");
  check("layers", COUNTED.includes("atlas_home:layers"), "counted");
  const sets = byAttr(panel, "data-set").map(b => [b.getAttribute("data-set"), b.getAttribute("aria-pressed")]);
  check("layers", sets.length === 6 && sets[0][0] === "everyday" && sets[0][1] === "true", sets);
  const kinds = byAttr(panel, "data-kind").map(b => b.getAttribute("data-kind"));
  check("layers", kinds.includes("all") && kinds.includes("light") && kinds.includes("motion"), kinds);
  click(byAttr(panel, "data-kind", "motion")[0]);
  check("layers", k.host.classFilter === "motion", k.host.classFilter);
  // The heat map's choices where the house has a temperature sensor.
  panel = byAttr(k.c, "data-homes-panel", "layers")[0];
  const heat = byAttr(panel, "data-heat").map(b => b.getAttribute("data-heat"));
  check("layers", heat.join(",") === "off,temp", heat);
  // Lines: the 3D view's drawing lines from the flat map, "In 3D", under this screen's own key.
  const lines = byAttr(panel, "data-line").map(r => r.getAttribute("data-line"));
  for (const key of ["lights", "glow", "motion_sensors", "doors", "people", "furniture", "room_names", "rain"]) check("layers", lines.includes(key), { key, lines });
  for (const key of ["light_taps", "scenes", "edgecut", "glass_walls", "roof", "theme"]) check("layers", !lines.includes(key), { notIn: key, lines });
  const glow = byAttr(panel, "data-line", "glow")[0];
  check("layers", glow.textContent.includes("In 3D"), glow.textContent);
  click(glow.querySelector(".lv-homes-tick") || glow.children[0]);
  check("layers", pref().glow === false, pref());
  // A set: Lights writes the lines it names, and is marked.
  panel = byAttr(k.c, "data-homes-panel", "layers")[0];
  click(byAttr(panel, "data-set", "security")[0]);
  const p = pref();
  check("layers", p.motion_sensors === undefined && p.glow === false && p.strips === false && p.locks === undefined && p.ripple_links === true, p);
  check("layers", COUNTED.includes("atlas_set:security"), "counted");
  panel = byAttr(k.c, "data-homes-panel", "layers")[0];
  check("layers", byAttr(panel, "data-set", "security")[0].getAttribute("aria-pressed") === "true", "Security marked");
  click(byAttr(panel, "data-set", "comfort")[0]);
  check("layers", k.host.heatmap === "temp", k.host.heatmap);
  // Back to house defaults: Layers' lines forgotten, the heat map off, every kind again.
  panel = byAttr(k.c, "data-homes-panel", "layers")[0];
  const foot = panel._all().find(n => n.textContent === "Back to house defaults" && n.localName === "button");
  click(foot);
  const after = pref();
  check("layers", !Object.keys(after).some(k2 => ["glow", "strips", "motion_sensors", "readouts", "ripple_links"].includes(k2)), after);
  check("layers", k.host.heatmap === null && k.host.classFilter === "all", [k.host.heatmap, k.host.classFilter]);
  // Escape puts it away.
  for (const l of winL.filter(l => l.t === "keydown")) l.fn({ key: "Escape" });
  check("layers", !byAttr(k.c, "data-homes-panel")[0] && view.homes === null, "Escape closes");
});

await tryCase("edge", async () => {
  const view = newView(), k = card(view);
  await settle();
  const edge = byAttr(k.c, "data-homes-edge")[0];
  check("edge", !!edge, "an edge");
  const floors = byAttr(edge, "data-floor").map(b => [b.getAttribute("data-floor"), b.textContent]);
  check("edge", floors.length === 3 && floors[0][1].includes("Upper") && floors[1][1].includes("Main") && floors[2][1].includes("All floors"), floors);
  check("edge", byAttr(edge, "data-floor")[0].querySelector(".lv-homes-fb").textContent === "2", "the top floor's badge is 2");
  click(byAttr(edge, "data-floor")[1]);
  check("edge", view.focusIdx !== 0, view.focusIdx);
  click(byAttr(byAttr(k.c, "data-homes-edge")[0], "data-floor", "0")[0]);
  check("edge", view.focusIdx === 0, view.focusIdx);
  const zoom = byAttr(byAttr(k.c, "data-homes-edge")[0], "data-homes-zoom")[0];
  click(zoom.children[2]);
  check("edge", Math.abs(view.zoom - 1.1) < 1e-9, view.zoom);
  click(zoom.children[0]); click(zoom.children[0]);
  check("edge", Math.abs(view.zoom - 0.9) < 1e-9, view.zoom);
  click(zoom.children[1]);
  check("edge", view.zoom === 1, view.zoom);
  const go = byAttr(byAttr(k.c, "data-homes-edge")[0], "data-homes-goto")[0];
  click(go);
  const menu = k.c._all().find(n => n.className === "lv-homes-menu");
  const items = menu ? menu._all().filter(n => n.localName === "button").map(b => b.textContent) : [];
  check("edge", items.includes("Whole house") && items.some(x => x.includes("Find active")), items);
  // No Walls ▾ or angles on the flat map.
  const foot = byAttr(k.c, "data-homes-foot")[0];
  check("edge", foot && foot.children.length === 0, foot && foot.children.length);
});

await tryCase("screen", async () => {
  localStorage.removeItem("padspan_la3d_show_homes");
  const view = newView(), k = card(view, { roomLines: ["robot_vacuum", "emergency_button"], robotCard: { node: () => null } });
  await settle();
  click(byAttr(k.c, "data-home", "screen")[0]);
  const panel = byAttr(k.c, "data-homes-panel", "screen")[0];
  check("screen", !!panel, "This screen opens");
  const lines = byAttr(panel, "data-line").map(r => r.getAttribute("data-line"));
  for (const key of ["light_taps", "light_buttons", "room_switch", "robot_vacuum", "emergency_button", "edgecut", "puzzle", "other_floors", "theme", "forest", "floor_outlines"]) check("screen", lines.includes(key), { key, lines });
  const secs = panel._all().filter(n => n.className === "lv-homes-sec").map(s => s.children[0].textContent);
  check("screen", ["What a tap does", "Cards and buttons", "Look", "Layout of the picture"].every(w => secs.some(x => x.startsWith(w))), secs);
  const acts = byAttr(panel, "data-homes-act").map(b => b.getAttribute("data-homes-act"));
  check("screen", ["full", "hide", "howto"].every(a => acts.includes(a)), acts);
  const doors = byAttr(panel, "data-homes-door").map(b => b.getAttribute("data-homes-door"));
  check("screen", ["settings", "builder", "panel", "refresh"].every(d => doors.includes(d)), doors);
  click(byAttr(panel, "data-homes-door", "settings")[0]);
  check("screen", DOORS.includes("settings"), DOORS);
  // A tick here writes the same key the ⋯ list wrote.
  click(byAttr(k.c, "data-home", "screen")[0]);
  const p2 = byAttr(k.c, "data-homes-panel", "screen")[0];
  click(byAttr(p2, "data-line", "edgecut")[0].children[0]);
  check("screen", pref().edgecut === true, pref());
  // Hide the controls: the rail folds to one button that brings them back.
  click(byAttr(byAttr(k.c, "data-homes-panel", "screen")[0], "data-homes-act", "hide")[0]);
  const rail = byAttr(k.c, "data-homes-rail")[0];
  check("screen", view.railHidden === true && rail.classList.contains("hidden"), "hidden");
  click(rail.children[rail.children.length - 1]);
  check("screen", view.railHidden === false && !rail.classList.contains("hidden"), "back");
});

await tryCase("scenes", async () => {
  const view = newView();
  const k = card(view, { addons: ["vacation"], wholeHousePresets: [{ name: "Evening", entities: { "light.kitchen": { state: "on" } } }],
    onWholeHouseApply: async () => ({}), onVacationModeEnable: async () => true, onVacationOptions: async () => true, presetCall: async () => ({}) });
  await settle();
  click(byAttr(k.c, "data-home", "scenes")[0]);
  const panel = byAttr(k.c, "data-homes-panel", "scenes")[0];
  check("scenes", !!panel, "Scenes opens");
  const secs = panel ? panel._all().filter(n => n.className === "lv-homes-sec").map(s => s.children[0].textContent) : [];
  check("scenes", secs[0] === "Vacation Mode" && secs.includes("Whole house presets"), secs);
  check("scenes", !!panel._all().find(n => typeof n.className === "string" && n.className.includes("lv-presetbar")), "the bar itself");
  check("scenes", byAttr(panel, "data-homes-vacation", "off").length === 1, "Vacation off");
  // Turn on is the Whole house bar's own way: two taps, then the host's call, its answer in the bar's line.
  let asked = 0;
  k.host.onVacationModeEnable = async () => { asked++; return true; };
  const on = byAttr(panel, "data-homes-vacation-on")[0];
  click(on);
  check("scenes", asked === 0 && /Yes, turn on Vacation Mode/.test(on.textContent), on && on.textContent);
  click(on);
  await flush(4);
  check("scenes", asked === 1, asked);
  const bar = panel._all().find(n => typeof n.className === "string" && n.className.includes("lv-presetbar"));
  // (The shim runs every timer at once: the bar's own wait words may come after its answer here.)
  check("scenes", bar && /Vacation Mode on ✓|No answer from Home Assistant yet/.test(bar.textContent), bar && bar.textContent);
});

await tryCase("press", async () => {
  // A press in progress is never swallowed by a repaint; a panel is drawn again only when what it shows changed.
  const view = newView(), k = card(view);
  await settle();
  click(byAttr(k.c, "data-home", "layers")[0]);
  const H = k.c._psHomes, p1 = byAttr(k.c, "data-homes-panel", "layers")[0];
  H.paint();
  check("press", byAttr(k.c, "data-homes-panel", "layers")[0] === p1, "an unchanged panel is the same node");
  const floorBtn = byAttr(byAttr(k.c, "data-homes-edge")[0], "data-floor")[0];
  // A finger down on a floor button; the poll asks for a repaint with something changed (the heat map).
  k.c.dispatchEvent({ type: "pointerdown", composedPath: () => [floorBtn, byAttr(k.c, "data-homes-edge")[0], k.c] });
  k.host.heatmap = "temp";
  H.paint();
  check("press", byAttr(k.c, "data-homes-panel", "layers")[0] === p1 && floorBtn.parentNode && byAttr(k.c, "data-homes-edge")[0].contains(floorBtn), "nothing replaced mid-press");
  k.c.dispatchEvent({ type: "click", composedPath: () => [floorBtn, k.c] });
  await flush(4);
  const p2 = byAttr(k.c, "data-homes-panel", "layers")[0];
  check("press", p2 && p2 !== p1, "drawn once the press has landed");
  check("press", byAttr(p2, "data-heat", "temp")[0].getAttribute("aria-pressed") === "true", "with what changed");
});

await tryCase("tip", async () => {
  // The ⋯ list's feature tip in Layers, under its head (the host's tip; none on a wall).
  let asked = null, said = [];
  const tip = (keys) => { asked = keys; return { id: "atlas_audio", title: "Audio", body: "Play music in a room", canGo: true, line: "room_controls",
    words: { go: "Show me", notNow: "Not now", off: "Off" }, go() { said.push("go"); }, notNow() { said.push("not_now"); }, off() { said.push("off"); } }; };
  const k = card(newView(), { roomControls: { looks: () => ({}), canMatch: () => false, openMatch() {}, switched() {} },
    house3d: { slot: "homes", settings: { atlas_3d_enabled: true }, telemetry() {}, admin: true, tip } });
  await settle();
  click(byAttr(k.c, "data-home", "layers")[0]);
  const row = byAttr(k.c, "data-homes-tip", "atlas_audio")[0];
  check("tip", !!row && Array.isArray(asked) && asked.includes("room_controls") && asked.includes("glow"), { row: !!row, asked });
  click(byAttr(row, "data-homes-tip-act", "go")[0]);
  const scr = byAttr(k.c, "data-homes-panel", "screen")[0];
  check("tip", said.includes("go") && !!scr && byAttr(scr, "data-line", "room_controls")[0].classList.contains("lv-homes-point"), "Show me points at the line in This screen");
  // Not on a wall.
  let asked2 = false;
  const kw = card(newView(), { wall: true, house3d: { slot: "homes", settings: { atlas_3d_enabled: true }, telemetry() {}, tip: () => { asked2 = true; return null; } } });
  await settle();
  click(byAttr(kw.c, "data-home", "layers")[0]);
  check("tip", !asked2 && !byAttr(kw.c, "data-homes-tip").length, "never on a wall");
});

await tryCase("homes", async () => {
  const HM = await import(pathToFileURL(join(WWW, "views", "atlas_homes.js")).href);
  for (const key of SHOW.SHOW_KEYS) check("homes", !!HM.LINE_HOMES[key], { key });
  for (const it of SHOW.SHOW_ITEMS) check("homes", !!HM.LINE_HOMES[it.key], { key: it.key });
  for (const [key, [home, group]] of Object.entries(HM.LINE_HOMES)) {
    check("homes", SHOW.SHOW_ITEMS.some(it => it.key === key) || HM.OWN_LINES.includes(key), { unknown: key });
    check("homes", home === "edge" || HM.GROUPS[home].some(([g]) => g === group), { key, home, group });
  }
  for (const k of HM.SET_KEYS) check("homes", HM.LINE_HOMES[k] && HM.LINE_HOMES[k][0] === "layers", { setKey: k });
  // The visitors' line is never in either ⋯ list (rowsOf leaves it out), and the 3D list's lines stay as they were.
  const rows = SHOW.rowsOf(SHOW.resolveShown({}, {}), {}).flatMap(g => g.rows.map(r => r.key));
  check("homes", !rows.includes("visitors") && rows.length === SHOW.SHOW_ITEMS.length - 1, rows.length);
});

await tryCase("reach", async () => {
  // This screen's head says only this screen changes; what in it reaches the whole house says so and asks first
  // (review C-5): the saved looks' Apply and Save view (Reset view always asked).
  let applied = 0, saved = 0;
  const k = card(newView(), { showcase: true, showcasePresets: [{ name: "Cozy", values: {} }], onApplyPreset: async () => { applied++; return {}; },
    saveView: async () => { saved++; } });
  await settle();
  click(byAttr(k.c, "data-home", "screen")[0]);
  const P = () => byAttr(k.c, "data-homes-panel", "screen")[0];
  const reach = byAttr(P(), "data-homes-reach", "house").map(n => n.textContent);
  check("reach", reach.length === 2 && reach.every(w => w.startsWith("Whole house")), reach);
  const bar = P()._all().find(n => typeof n.className === "string" && n.className.includes("lv-presetbar"));
  const sel = bar && bar._all().find(n => n.localName === "select");
  const apply = bar && bar._all().find(n => n.localName === "button" && n.textContent === "Apply");
  if (sel) { sel.value = "Cozy"; }
  // (Only the short timers run between the taps: the shim runs every timer at once, the two-tap's own 10 s too.)
  click(apply);
  await flush(2, 100);
  check("reach", applied === 0 && apply && /Yes, change the house's look/.test(apply.textContent), [applied, apply && apply.textContent]);
  click(apply);
  await flush(4);
  check("reach", applied === 1, applied);
  const save = P()._all().find(n => n.localName === "button" && n.textContent === "Save view");
  click(save);
  await flush(2, 100);
  check("reach", saved === 0 && /Yes, save it for every screen/.test(save.textContent), [saved, save && save.textContent]);
  click(save);
  await flush(4);
  check("reach", saved === 1, saved);
});

await tryCase("own", async () => {
  // A screen's own lines are kept beside the sets (review C-2): with ticks of its own (no set's), "My own" is marked;
  // picking a set never destroys them and "My own" brings them back; each set says what it is in one line.
  localStorage.removeItem("padspan_la3d_show_ownw"); localStorage.removeItem("padspan_la3d_own_lines_ownw");
  localStorage.setItem("padspan_la3d_show_ownw", JSON.stringify({ room_names: false, room_outlines: false, scan_furniture: true }));
  const k = card(newView(), { screen: { slot: "ownw", shownAt: 1 } });
  await settle();
  const P = () => byAttr(k.c, "data-homes-panel", "layers")[0];
  const pressed = () => byAttr(P(), "data-set").filter(b => b.getAttribute("aria-pressed") === "true").map(b => b.getAttribute("data-set"));
  const mine = () => JSON.parse(localStorage.getItem("padspan_la3d_show_ownw") || "{}");
  click(byAttr(k.c, "data-home", "layers")[0]);
  check("own", pressed().join() === "own", pressed());
  check("own", /My own: Your own lines/.test(byAttr(P(), "data-homes-set-about")[0].textContent), byAttr(P(), "data-homes-set-about")[0].textContent);
  click(byAttr(P(), "data-set", "everyday")[0]);
  check("own", pressed().join() === "everyday" && JSON.stringify(mine()) === "{}", [pressed(), mine()]);
  check("own", /Everyday: Every line as the house's settings say/.test(byAttr(P(), "data-homes-set-about")[0].textContent), "Everyday says what it is");
  click(byAttr(P(), "data-set", "lights")[0]);
  click(byAttr(P(), "data-set", "own")[0]);
  const back = mine();
  check("own", back.room_names === false && back.room_outlines === false && back.scan_furniture === true && pressed().join() === "own", [back, pressed()]);
  check("own", COUNTED.includes("atlas_set:own"), "counted");
  // A tick while a set is marked: that set, changed (its name says so), kept as the picture; "My own" untouched.
  click(byAttr(P(), "data-set", "everyday")[0]);
  click(byAttr(P(), "data-line", "glow")[0].children[0]);
  const ev = byAttr(P(), "data-set", "everyday")[0];
  check("own", pressed().join() === "everyday" && ev.textContent === "Everyday (changed)" && mine().glow === false, [pressed(), ev.textContent, mine()]);
  check("own", /^Everyday \(changed\): /.test(byAttr(P(), "data-homes-set-about")[0].textContent), byAttr(P(), "data-homes-set-about")[0].textContent);
  click(byAttr(P(), "data-set", "own")[0]);
  const back2 = mine();
  check("own", back2.room_names === false && back2.room_outlines === false && back2.scan_furniture === true && !("glow" in back2), back2);
  // Pressed again, a changed set is the set as defined.
  click(byAttr(P(), "data-set", "everyday")[0]);
  click(byAttr(P(), "data-line", "glow")[0].children[0]);
  click(byAttr(P(), "data-set", "everyday")[0]);
  check("own", JSON.stringify(mine()) === "{}" && byAttr(P(), "data-set", "everyday")[0].textContent === "Everyday", [mine()]);
  // A screen nobody changed: Everyday marked, no "My own" (the first open changes nothing).
  const k2 = card(newView(), { screen: { slot: "ownw2", shownAt: 1 } });
  await settle();
  click(byAttr(k2.c, "data-home", "layers")[0]);
  const p2 = byAttr(k2.c, "data-homes-panel", "layers")[0];
  check("own", byAttr(p2, "data-set", "everyday")[0].getAttribute("aria-pressed") === "true" && !byAttr(p2, "data-set", "own").length, "untouched: Everyday, no My own");
});

await tryCase("own_seq", async () => {
  // "My own" is the person's own choice: only an edit made while it is picked changes it (the re-check of c99110535:
  // own → a set → one tick → another set → My own gave back the tweaked set). The re-check's sequence, then three
  // longer random ones with reloads and trips to the rail layout (its ⋯ list, ticked there too), against a model that
  // changes "My own" only on an edit made while it is marked. Back in the rail layout, its ⋯ list shows what the
  // regrouped Layers showed last (the same saved keys).
  const HM = await import(pathToFileURL(join(WWW, "views", "atlas_homes.js")).href);
  let heatNow = null;
  const seen = { restored: 0, setTicked: 0, railTicked: 0, ownTicked: 0, reloads: 0 };
  const run = async (slot, start, steps, seed) => {
    localStorage.removeItem(`padspan_la3d_show_${slot}`); localStorage.removeItem(`padspan_la3d_own_lines_${slot}`);
    localStorage.removeItem(`padspan_lv_furniture_${slot}`); heatNow = null;
    localStorage.setItem(`padspan_la3d_show_${slot}`, JSON.stringify(start));
    let rnd = seed;
    const r = (n) => { rnd = (rnd * 1103515245 + 12345) % 2147483648; return rnd % n; };
    const mount = async (homes) => {
      const k = card(newView(), { screen: { slot, shownAt: 1 }, layoutHomes: homes, heatmap: heatNow,
        house3d: { slot: "homes", settings: { atlas_3d_enabled: true }, telemetry() {}, admin: true, load: async () => null },
        onHeatmap(h) { this.heatmap = h; heatNow = h; } });
      await settle();
      if (homes) click(byAttr(k.c, "data-home", "layers")[0]);
      return k;
    };
    const lines = () => {
      const o = JSON.parse(localStorage.getItem(`padspan_la3d_show_${slot}`) || "{}"), sub = {};
      for (const key of HM.SET_KEYS) if (typeof o[key] === "boolean") sub[key] = o[key];
      return JSON.stringify([sub, localStorage.getItem(`padspan_lv_furniture_${slot}`), heatNow]);
    };
    let k = await mount(true);
    const P = () => byAttr(k.c, "data-homes-panel", "layers")[0];
    const marked = () => byAttr(P(), "data-set").filter(b => b.getAttribute("aria-pressed") === "true").map(b => b.getAttribute("data-set")).join();
    const ticks = () => Object.fromEntries(byAttr(P(), "data-line").map(row => [row.getAttribute("data-line"), row.children[0].getAttribute("aria-checked")]));
    let own = marked() === "own" ? lines() : null;            // the model: "My own" as the person last set it
    // Own lines that are every line at the house's default are Everyday's: no "My own" is offered for them.
    const plain = (o) => { const [sub, furn, heat] = JSON.parse(o); return !Object.keys(sub).length && furn === null && heat === null; };
    const defs = {};                                          // each set as it reads when picked (the same every time)
    const log = [];
    for (const step of steps) {
      // A tick that leaves for Settings (People off for the house) put Layers away: open again, as the person would.
      if (!P()) click(byAttr(k.c, "data-home", "layers")[0]);
      const was = marked(), act = typeof step === "function" ? step(r, was) : step;
      log.push(act);
      if (act.startsWith("set:")) {
        const name = act.slice(4);
        click(byAttr(P(), "data-set", name)[0]);
        const now = lines(), chip = byAttr(P(), "data-set", name)[0];
        if (defs[name] === undefined) defs[name] = now;
        check("own_seq", marked() === name && now === defs[name] && chip.textContent === HM.SETS[name].words(), { log, marked: marked(), now, def: defs[name], text: chip.textContent });
      } else if (act === "own") {
        const b = byAttr(P(), "data-set", "own")[0];
        if (!b) { check("own_seq", own === null || plain(own), { log, why: "My own kept but not offered", own }); continue; }
        if (was !== "own") seen.restored++;
        click(b);
        check("own_seq", marked() === "own" && lines() === own, { log, got: lines(), own });
      } else if (act.startsWith("tick:")) {
        const key = act.slice(5), row = byAttr(P(), "data-line", key)[0];
        if (!row || row.children[0].getAttribute("aria-disabled") === "true") continue;
        // A set marked as it is (never pressed here: the screen's first look) is its definition.
        if (was !== "own" && defs[was] === undefined && byAttr(P(), "data-set", was)[0].textContent === HM.SETS[was].words()) defs[was] = lines();
        click(row.children[0]);
        if (!P()) click(byAttr(k.c, "data-home", "layers")[0]);
        if (was === "own") { own = lines(); seen.ownTicked++; }  // an edit while "My own" is picked: it is the person's own
        else {
          seen.setTicked++;
          const chip = byAttr(P(), "data-set", was)[0], same = lines() === defs[was];
          check("own_seq", marked() === was && chip.textContent === (same ? HM.SETS[was].words() : `${HM.SETS[was].words()} (changed)`),
            { log, marked: marked(), text: chip.textContent });
        }
      } else if (act === "reload") {
        const m = marked(), now = lines(), tk = ticks();
        k = await mount(true);
        seen.reloads++;
        check("own_seq", marked() === m && lines() === now && JSON.stringify(ticks()) === JSON.stringify(tk), { log, was: m, now: marked() });
      } else if (act.startsWith("rail")) {
        // The rail layout on this screen: its ⋯ list ticks as the regrouped Layers did; a tick there is an edit too.
        const m = marked(), tk = ticks();
        const rail = await mount(false);
        click(rail.c._all().find(n => typeof n.className === "string" && /\bla3d-flatmore\b/.test(n.className)));
        const rows = byAttr(rail.c, "data-show");
        check("own_seq", rows.length > 3, { log, rows: rows.length });
        for (const row of rows) {
          const key = row.getAttribute("data-show"), tick = row.children[0];
          if (tk[key] !== undefined) check("own_seq", tick.getAttribute("aria-checked") === tk[key], { log, key, rail: tick.getAttribute("aria-checked"), layers: tk[key] });
        }
        // Its drawing lines change there by its own furniture switch (its ⋯ list holds the flat map's lines only).
        const furn = rail.c._all().find(n => n.attributes && "data-lv-furniture" in n.attributes);
        if (act === "rail:tick" && furn) {
          click(furn);
          seen.railTicked++;
          if (m === "own") own = lines();
        }
        k = await mount(true);
        check("own_seq", marked() === m, { log, before: m, after: marked() });
      }
    }
    // At the end, "My own" gives back exactly the model's.
    const b = byAttr(P(), "data-set", "own")[0];
    if (own !== null && b) { click(b); check("own_seq", lines() === own, { log, end: lines(), own }); }
    check("own_seq", own === null || plain(own) || !!b, { log, why: "My own lost", own });
    return log.length;
  };
  // The re-check's: own lines (room names off, glow off) → Lights → untick LED strips → Comfort → My own.
  await run("seq0", { room_names: false, glow: false }, ["set:lights", "tick:strips", "set:comfort", "own"], 1);
  // Three longer ones.
  const keys = HM.SET_KEYS.filter(x => !["codes", "radios", "scan_furniture"].includes(x));
  const pick = (r, was) => {
    const n = r(100);
    if (n < 40) return `tick:${keys[r(keys.length)]}`;
    if (n < 65) return `set:${HM.SET_NAMES[r(HM.SET_NAMES.length)]}`;
    if (n < 82) return "own";
    if (n < 90) return "reload";
    return n < 95 ? "rail" : "rail:tick";
  };
  let n = 0;
  for (const [slot, seed, start] of [["seq1", 7, { room_names: false, doors: false }], ["seq2", 42, { glow: false, readouts: true }], ["seq3", 2026, {}]])
    n += await run(slot, start, Array.from({ length: 60 }, () => pick), seed);
  check("own_seq", n >= 180 && Object.values(seen).every(v => v >= 3), { n, seen });
});

await tryCase("notes", async () => {
  // On the flat map the lines only 3D draws say what 3D says of them (review C-6): here what the 3D view last said on
  // this screen (kept while it showed); without it, as before (no note).
  localStorage.setItem("padspan_la3d_said3d_notes", JSON.stringify({ ready: { windows: { text: "No windows are drawn yet. Set it up?", go: "walls", perm: null, button: "Yes ›" } },
    house: { radios: false, codes: true, rain: true, trails: false } }));
  const k = card(newView(), { screen: { slot: "notes", shownAt: 1 } });
  await settle();
  click(byAttr(k.c, "data-home", "layers")[0]);
  const P = byAttr(k.c, "data-homes-panel", "layers")[0];
  const win = byAttr(P, "data-line", "windows")[0], note = byAttr(P, "data-setup", "windows")[0];
  check("notes", win && win.children[0].getAttribute("aria-checked") === "false" && win.children[0].getAttribute("aria-disabled") === "true", win && win.children[0].attributes);
  check("notes", note && /No windows are drawn yet/.test(note.textContent), note && note.textContent);
  const head = P._all().filter(n => n.className === "lv-homes-sec").map(sx => sx.children[0].textContent).find(w => w.startsWith("Doors, windows and locks"));
  check("notes", head && !/5 of 5/.test(head), head);
  // A screen that never showed 3D (nothing kept): the 3D view's own rule from the data alone (live_aboard.js readyFor,
  // its module asked for as the 3D button would): this house has no window, and says so as 3D would.
  const k2 = card(newView(), { screen: { slot: "notes2", shownAt: 1 } });
  await settle();
  click(byAttr(k2.c, "data-home", "layers")[0]);
  let note2 = null;
  for (let i = 0; i < 40 && !note2; i++) {
    await settle();
    k2.c._psHomes.paint();
    note2 = byAttr(byAttr(k2.c, "data-homes-panel", "layers")[0], "data-setup", "windows")[0] || null;
  }
  check("notes", note2 && /No windows are drawn yet/.test(note2.textContent), "a first visit: no word of 3D's");
});

await tryCase("fold", async () => {
  // Long lists fold (review C-4, lists grouped at about eight): a group of more than FOLD rows under its head is one
  // row with its head, how many and the one picked in it; opened, its rows under it; a short group stays as it is.
  const HM = await import(pathToFileURL(join(WWW, "views", "atlas_homes.js")).href);
  const rooms = (n, on) => Array.from({ length: n }, (_, i) => ({ text: `Room ${i + 1}`, on: i === on ? true : undefined, act() {} }));
  const items = [{ text: "Whole house", act() {} }, null, { head: "Main" }, ...rooms(HM.FOLD + 2, 3), { head: "Upper" }, ...rooms(3, -1)];
  const view = {}, F = HM.foldsOf(view);
  const shut = HM.foldItems(items, F.open, F.toggle);
  const row = shut.items.find(it => it && it.data === "homes-fold");
  check("fold", row && /^▸ Main · Room 4 \(10\)$/.test(row.text)
    && shut.items.filter(it => it && /^Room /.test(it.text)).length === 3 && shut.items.some(it => it && it.head === "Upper")
    && JSON.stringify(shut.folds) === JSON.stringify([{ head: "Main", open: false }]), shut.items.map(it => it && (it.text || it.head)));
  row.act();                                                   // opened: kept on the view as plain words
  const opened = HM.foldItems(items, HM.foldsOf(view).open, F.toggle);
  check("fold", JSON.stringify(view.homesFolds) === JSON.stringify(["Main"]) && opened.items.filter(it => it && /^Room /.test(it.text)).length === HM.FOLD + 5
    && opened.items.find(it => it && it.data === "homes-fold").text === `▾ Main (${HM.FOLD + 2})`, opened.items.map(it => it && (it.text || it.head)));
  check("fold", HM.foldItems(items.slice(0, 2), new Set(), () => {}).items.length === 2, "nothing to fold");
});

await tryCase("visitors", async () => {
  // One key for the Visitors line (review Choice 8): unticked in the regrouped arrangement, the rail layout on this
  // screen leaves the card out too; a screen that never set it has the card in both.
  const vcard = document.createElement("div");
  vcard.setAttribute("data-visitors-test", "");
  const visitorsCard = { node: () => vcard };
  const placed = (k) => k.c._all().includes(vcard);
  // The page's screen and 3D slots are one ("atlas" on the sidebar): the same here.
  const house3d = { slot: "vis", settings: { atlas_3d_enabled: true }, telemetry() {}, admin: true };
  localStorage.removeItem("padspan_la3d_show_vis");
  const r0 = card(newView(), { layoutHomes: false, visitorsCard, house3d, screen: { slot: "vis", shownAt: 1 } });
  await settle();
  check("visitors", placed(r0), "the rail layout: the card, as ever");
  const k = card(newView(), { visitorsCard, house3d, screen: { slot: "vis", shownAt: 1 } });
  await settle();
  click(byAttr(k.c, "data-home", "screen")[0]);
  const vrow = byAttr(byAttr(k.c, "data-homes-panel", "screen")[0], "data-line", "visitors")[0];
  click(vrow.children[0]);
  check("visitors", JSON.parse(localStorage.getItem("padspan_la3d_show_vis") || "{}").visitors === false && !placed(k), "unticked in the regrouped arrangement");
  const r1 = card(newView(), { layoutHomes: false, visitorsCard, house3d, screen: { slot: "vis", shownAt: 1 } });
  await settle();
  check("visitors", !placed(r1), "the rail layout reads the same key");
});

await tryCase("perm", async () => {
  // People off for the house (review D-6): an administrator off a wall taps the greyed line and gets what its note's
  // button gives, Settings → Atlas (never Live Aboard's hidden Views ▾ and its whole-house switch); on a wall, and for
  // anyone else, the line only says where it is set, greyed, nothing to tap.
  DOORS.length = 0;
  const k = card(newView(), { house3d: { slot: "homes", settings: { atlas_3d_enabled: true, atlas_3d_people: false }, telemetry() {}, admin: true } });
  await settle();
  click(byAttr(k.c, "data-home", "layers")[0]);
  let row = byAttr(byAttr(k.c, "data-homes-panel", "layers")[0], "data-line", "people")[0];
  const tick = row && row.children[0];
  check("perm", tick && tick.getAttribute("aria-disabled") !== "true", "an administrator's tick is live");
  const note = byAttr(byAttr(k.c, "data-homes-panel", "layers")[0], "data-setup", "people")[0];
  check("perm", note && /Settings → Atlas/.test(note.textContent) && !/Views ▾/.test(note.textContent), note && note.textContent);
  const shown = JSON.stringify(localStorage.getItem("padspan_la3d_show_homes"));
  click(tick);
  check("perm", DOORS.includes("settings"), DOORS);
  check("perm", JSON.stringify(localStorage.getItem("padspan_la3d_show_homes")) === shown, "the tick wrote nothing");
  // A wall: no door out, the line greyed and says where.
  const kw = card(newView(), { wall: true, homesDoors: { refresh() {} },
    house3d: { slot: "homes", settings: { atlas_3d_enabled: true, atlas_3d_people: false }, telemetry() {}, admin: true } });
  await settle();
  click(byAttr(kw.c, "data-home", "layers")[0]);
  row = byAttr(byAttr(kw.c, "data-homes-panel", "layers")[0], "data-line", "people")[0];
  check("perm", row && row.children[0].getAttribute("aria-disabled") === "true", "greyed on a wall");
  const wnote = byAttr(byAttr(kw.c, "data-homes-panel", "layers")[0], "data-setup", "people")[0];
  check("perm", wnote && /Settings → Atlas/.test(wnote.textContent) && !wnote.children.some(c => c.localName === "button"), wnote && wnote.textContent);
  // The one way a line is drawn (live_aboard_show.js showRow, the ⋯ list's and the panels'): a perm line's tick does what
  // its note's button does, and never ticks.
  check("perm", typeof SHOW.showRow === "function", "showRow exported");
  if (typeof SHOW.showRow === "function") {
    const did = [];
    const r = { key: "people", words: "People", hint: "h", on: false, setup: { text: "off", perm: "people", button: "Go ›" }, link: null };
    const [prow] = SHOW.showRow(document, r, { cls: { row: "r", tick: "t", box: "b", name: "n", note: "o", wall: "w", not: "x", link: "l", setup: "s" },
      attr: "data-line", role: "checkbox", wall: false, toggle: () => did.push("toggle"), setup: () => did.push("setup"), go() {}, canGo: () => true, close: () => did.push("close") });
    click(prow.children[0]);
    check("perm", did.join(",") === "close,setup", did);
  }
});

await tryCase("fit", async () => {
  // The edge column's room (review C-1): the drawing's frame widened on the right by what the column covers, so the
  // house fitted as ever ends that far short of the stage's edge; nothing of the stage's own styles changes.
  const vbOf = (c) => { const st = c._all().find(n => n.className === "lv-stage"); const m = /viewBox="([^"]+)"/.exec((st && (st._html || st.innerHTML)) || ""); return m ? m[1].split(" ").map(Number) : null; };
  const k0 = card(newView());
  await settle();
  const v = newView();
  v.homesFree = { r: 180, w: 1176, h: 621 };
  const k1 = card(v);
  await settle();
  const a = vbOf(k0.c), b = vbOf(k1.c);
  check("fit", a && b && a[0] === b[0] && a[1] === b[1] && a[3] === b[3], { a, b });
  // Desk (drawn as wide as the stage): the house keeps (1176 - 180) / 1176 of the drawing's width.
  check("fit", a && b && Math.abs(a[2] / b[2] - (1176 - 180) / 1176) < 0.002, { a, b, share: a && b && a[2] / b[2] });
  const st = k1.c._all().find(n => n.className === "lv-stage");
  check("fit", st && !st.style.width && !st.style.marginLeft && !st.style.paddingRight, st && st.style.cssText);
  // A wall drawn as tall as its stage with room beside it: px of the drawing's own width is kept free.
  const svg = `<svg viewBox="-30 10 600 400" width="100%"><rect x="-30" y="10" width="600" height="400"/></svg>`;
  const wall = LM.padRight(svg, 180, 1176, 621, true), wvb = /viewBox="([^"]+)"/.exec(wall)[1].split(" ").map(Number);
  check("fit", Math.abs(wvb[2] - 600 / (1 - 180 / (621 * 1.5 + 180))) < 0.02 && wall.includes(`width="${wvb[2]}"`), wall);
  check("fit", LM.padRight(svg, 0, 1176, 621, true) === svg && LM.padRight("<svg>", 180, 1176, 621, false) === "<svg>", "nothing to keep: as it was");
  // Off (the rail layout), a measure on the view changes nothing.
  const vr = newView();
  vr.homesFree = { r: 180, w: 1176, h: 621 };
  const kr = card(vr, { layoutHomes: false }), kr0 = card(newView(), { layoutHomes: false });
  await settle();
  check("fit", JSON.stringify(vbOf(kr.c)) === JSON.stringify(vbOf(kr0.c)), [vbOf(kr.c), vbOf(kr0.c)]);
});

await tryCase("idle", async () => {
  // A wall's idle fade puts an open panel and menu away (review D-4), watched only while one is open; off a wall the
  // fade does not exist. Live Aboard going home by itself closes them through the drawer path (onTouch).
  const seen = [];
  const MO = globalThis.MutationObserver;
  globalThis.MutationObserver = class { constructor(fn) { this.fn = fn; this.on = false; seen.push(this); } observe() { this.on = true; } disconnect() { this.on = false; } };
  try {
    const hostEl = document.createElement("div");
    hostEl.setAttribute("data-wall", ""); hostEl.setAttribute("data-wall-active", "");
    const k = card(newView(), { wall: true });
    await settle();
    k.c.getRootNode = () => ({ host: hostEl, querySelector: () => null });
    click(byAttr(k.c, "data-home", "layers")[0]);
    check("idle", !!byAttr(k.c, "data-homes-panel", "layers")[0] && seen.some(m => m.on), "watched while open");
    hostEl.removeAttribute("data-wall-active");
    for (const m of seen.filter(x => x.on)) m.fn([]);
    check("idle", !byAttr(k.c, "data-homes-panel")[0] && !seen.some(m => m.on), "the fade put it away, and the watch went with it");
    // The same for Go to ▾'s menu.
    hostEl.setAttribute("data-wall-active", "");
    click(byAttr(byAttr(k.c, "data-homes-edge")[0], "data-homes-goto")[0]);
    check("idle", !!k.c._all().find(n => n.className === "lv-homes-menu"), "a menu open");
    hostEl.removeAttribute("data-wall-active");
    for (const m of seen.filter(x => x.on)) m.fn([]);
    check("idle", !k.c._all().find(n => n.className === "lv-homes-menu"), "the fade put the menu away");
  } finally { globalThis.MutationObserver = MO; }
});

await tryCase("full", async () => {
  // Full screen keeps every control reachable on every form, by one rule (review D-5): what the arrangement has is laid
  // over the box the full-screen view covers, columns on a desk or a wall, rows at its foot on a phone; at rest again,
  // the CSS's own places.
  const MM = globalThis.matchMedia;
  const run = async (phone) => {
    globalThis.matchMedia = (q) => ({ matches: phone && /max-width:600px/.test(q), addEventListener() {}, removeEventListener() {} });
    const k = card(newView());
    await settle();
    const box = phone ? { left: 0, top: 0, right: 390, bottom: 844, width: 390, height: 844 } : { left: 300, top: 50, right: 1280, bottom: 900, width: 980, height: 850 };
    const vw = globalThis.innerWidth, vh = globalThis.innerHeight;
    globalThis.innerWidth = phone ? 390 : 1280; globalThis.innerHeight = phone ? 844 : 900;
    k.c.getBoundingClientRect = () => box;
    k.c.getRootNode = () => ({ host: { getBoundingClientRect: () => box }, querySelector: () => null });
    // This screen → Full screen, as a person presses it (atlas_screen.js: the map over the panel where the browser's full
    // screen is not to be had, here).
    click(byAttr(k.c, "data-home", "screen")[0]);
    click(byAttr(byAttr(k.c, "data-homes-panel", "screen")[0], "data-homes-act", "full")[0]);
    await flush(6);
    check("full", k.c.classList.contains("lv-alone"), "full screen on");
    const rail = byAttr(k.c, "data-homes-rail")[0], edge = byAttr(k.c, "data-homes-edge")[0];
    Object.defineProperty(rail, "offsetHeight", { configurable: true, value: 76 });
    Object.defineProperty(rail, "offsetWidth", { configurable: true, value: 88 });
    Object.defineProperty(edge, "offsetHeight", { configurable: true, value: 58 });
    k.c._psHomes.place();
    const st = (n) => ({ position: n.style.position, left: n.style.left, right: n.style.right, top: n.style.top, bottom: n.style.bottom, width: n.style.width, z: n.style.zIndex });
    const r = st(rail), e = st(edge);
    if (phone) {
      check("full", r.position === "fixed" && r.left === "0px" && r.bottom === "0px" && r.width === "390px" && Number(r.z) > 45, { phone: true, rail: r });
      check("full", e.position === "fixed" && e.left === "0px" && e.bottom === "76px" && e.width === "390px" && Number(e.z) > 45, { phone: true, edge: e });
    } else {
      check("full", r.position === "fixed" && r.left === "300px" && r.top === "50px" && Number(r.z) > 45, { rail: r });
      check("full", e.position === "fixed" && e.right === "12px" && Number(e.z) > 45, { edge: e });
    }
    // Back at rest (Leave full screen): the inline places go, the CSS's own come back.
    click(byAttr(k.c, "data-home", "screen")[0]);
    click(byAttr(byAttr(k.c, "data-homes-panel", "screen")[0], "data-homes-act", "full")[0]);
    await flush(6);
    k.c._psHomes.place();
    check("full", !rail.style.position && !rail.style.left && !rail.style.bottom && !edge.style.position, { rest: [st(rail), st(edge)] });
    globalThis.innerWidth = vw; globalThis.innerHeight = vh;
  };
  try { await run(false); await run(true); } finally { globalThis.matchMedia = MM; }
});

await tryCase("everything", async () => {
  // Every control the rail layout offers (its rail and every drawer, run here, never a list typed out) has a control in
  // the regrouped arrangement; every line the panels are handed is drawn (none without a home); ⇕ Explode among them.
  const FULL = { showcase: true, showcasePresets: [{ name: "Cozy" }], onApplyPreset() {}, addons: ["vacation"],
    wholeHousePresets: [{ name: "Evening", entities: { "light.kitchen": { state: "on" } } }], onWholeHouseApply: async () => ({}),
    onVacationModeEnable: async () => true, onVacationOptions: async () => true, presetCall: async () => ({}),
    roomLines: ["robot_vacuum", "robot_button", "emergency_button", "room_shades", "room_climate", "energy"], robotCard: { node: () => null },
    house3d: { slot: "homes", settings: { atlas_3d_enabled: true }, telemetry() {}, admin: true, load: async () => null } };
  localStorage.removeItem("padspan_la3d_show_homes");
  const rail = card(newView(), { ...FULL, layoutHomes: false, screen: { slot: "railwalk", shownAt: 1 } });
  await settle();
  const railEl = rail.c._all().find(n => typeof n.className === "string" && /^lv-rail\b/.test(n.className));
  const drawers = rail.c._all().filter(n => typeof n.className === "string" && /\blv-drawer\b/.test(n.className));
  const old = [];
  for (const b of railEl ? railEl.children : []) old.push({ where: "rail", n: b });
  for (const d of drawers) for (const n of d._all()) if (["button", "select", "input"].includes(n.localName)) old.push({ where: "drawer", n });
  const cls = (n) => (typeof n.className === "string" ? n.className : "");
  const inBar = (n) => { for (let p = n; p; p = p.parentNode) if (/\blv-presetbar\b/.test(cls(p))) return p; return null; };
  const label = (bar) => { const l = bar.children.find(c => /\blv-lbl\b/.test(cls(c))); return l ? l.textContent : ""; };
  // What each old control is, by its own markers (data attributes, classes, the drawer it sits in); a control none of
  // these know has no known home, and fails.
  const kindOf = ({ where, n }) => {
    const a = n.attributes || {};
    if (where === "rail") {
      if (n._drawer) return null;                                    // a drawer's button: its contents are walked
      if ("data-la3d-switch" in a) return "look";
      if (/\bla3d-flatmore\b/.test(cls(n))) return "lines";
      const icon = n.querySelector(".lv-railicon");
      if (icon && /^[‹›]$/.test(icon.textContent)) return "hide";
      if ((rail.host.railActions || []).some(x => x.title === a.title)) return "announce";
      return "?rail";
    }
    const bar = inBar(n);
    if (bar) return label(bar) === "Whole house" ? "house_bar" : "look_bar";
    if ("data-lv-furniture" in a) return "furniture";
    if (/\bfloor\b/.test(cls(n)) && /\blv-chipbtn\b/.test(cls(n))) return `floor:${n._floorIdx}`;
    if (/\blv-chipbtn\b/.test(cls(n)) && /Heatmap|♨/.test(n.textContent + (a.title || ""))) return "heat";
    if (/\blv-chipbtn\b/.test(cls(n))) return "kind";
    if (/Find active/.test(n.textContent)) return "find";
    if (n.localName === "input" && a.type === "range") return "layout";
    if (n.localName === "input" && n.type === "range") return "layout";
    for (let p = n.parentNode; p; p = p.parentNode) if (/\blv-zoomseg\b/.test(cls(p))) {
      if ("data-la3d-pick" in a || /Live Aboard|Map/.test(n.textContent)) return "look";
      return "zoom";
    }
    return `?${n.localName}:${n.textContent || a.title || ""}`;
  };
  const kinds = old.map(o => ({ k: kindOf(o), text: (o.n.textContent || "").slice(0, 40) })).filter(x => x.k);
  check("everything", kinds.length > 15, kinds.length);
  // The walk is not passing because it found nothing: every kind of control the rail layout has here was met.
  const met = new Set(kinds.map(x => x.k.replace(/:.*/, "")));
  for (const want of ["look", "lines", "hide", "announce", "house_bar", "look_bar", "floor", "heat", "kind", "find", "zoom"]) check("everything", met.has(want), { notMet: want, met: [...met] });
  for (const x of kinds) check("everything", !x.k.startsWith("?"), { noHomeKnown: x });
  // The regrouped card, every panel opened: each kind has its control.
  localStorage.removeItem("padspan_la3d_show_homes");
  const k = card(newView(), { ...FULL, screen: { slot: "homeswalk", shownAt: 1 } });
  await settle();
  const H = k.c._psHomes;
  const panelOf = (name) => { H.open(name); return byAttr(k.c, "data-homes-panel", name)[0]; };
  const L = panelOf("layers"), Ls = L ? byAttr(L, "data-line").map(r => r.getAttribute("data-line")) : [];
  const heatOk = L && byAttr(L, "data-homes-heat").length === 1, kindsOk = L ? byAttr(L, "data-kind").map(b => b.getAttribute("data-kind")) : [];
  const T = panelOf("screen"), Ts = T ? byAttr(T, "data-line").map(r => r.getAttribute("data-line")) : [];
  const tBars = T ? T._all().filter(n => /\blv-presetbar\b/.test(cls(n))).map(label) : [];
  const tRange = T ? T._all().some(n => n.localName === "input" && (n.type === "range" || (n.attributes || {}).type === "range")) : false;
  const tHide = T ? byAttr(T, "data-homes-act", "hide").length === 1 : false;
  const S = panelOf("scenes"), sBars = S ? S._all().filter(n => /\blv-presetbar\b/.test(cls(n))).map(label) : [];
  H.close();
  const edge = byAttr(k.c, "data-homes-edge")[0];
  click(byAttr(edge, "data-homes-goto")[0]);
  const menu = k.c._all().find(n => n.className === "lv-homes-menu");
  const goWords = menu ? menu._all().filter(n => n.localName === "button").map(b => b.textContent) : [];
  const has = {
    look: byAttr(edge, "data-homes-look").length === 1, lines: Ls.length > 10 && Ts.length > 5, hide: tHide,
    announce: byAttr(k.c, "data-home", "announce").length === 1, house_bar: sBars.includes("Whole house"), look_bar: tBars.includes("Presets"),
    furniture: Ls.includes("furniture"), heat: heatOk, find: goWords.some(w => w.includes("Find active")), layout: tRange,
    zoom: byAttr(edge, "data-homes-zoom").length === 1 && byAttr(edge, "data-homes-zoom")[0].children.length === 3,
  };
  for (const x of kinds) {
    if (x.k.startsWith("floor:")) { const i = x.k.slice(6); check("everything", byAttr(edge, "data-floor", i).length === 1, { floor: i }); continue; }
    if (x.k === "kind") { check("everything", kindsOk.length > 1, { kinds: kindsOk }); continue; }
    if (!x.k.startsWith("?")) check("everything", has[x.k] === true, { missing: x });
  }
  // The ⋯ lists' lines (live_aboard_show.js SHOW_ITEMS): each has its home in the ONE list, and every line the panels
  // are handed is drawn (none without a home); Explode (a line of the host's own) among them.
  const HM = await import(pathToFileURL(join(WWW, "views", "atlas_homes.js")).href);
  for (const it of SHOW.SHOW_ITEMS) if (!it.later) check("everything", !!HM.LINE_HOMES[it.key], { lineWithoutHome: it.key });
  check("everything", Ls.concat(Ts).includes("explode"), { explode: [Ls, Ts] });
  check("everything", H._state().unhomed.length === 0, H._state().unhomed);
  for (const key of [...Ls, ...Ts]) check("everything", !!HM.LINE_HOMES[key], { drawnWithoutHome: key });
});

console.log(JSON.stringify({ cases, failures }));
process.exit(0);
