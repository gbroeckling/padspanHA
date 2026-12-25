// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard readable and reachable on touch (the interface review, 2026-12-24, step 1: nothing moves), run for real
// under the DOM shim with a stub GL (tests/js/stub_gl.mjs), views/live_aboard.js and its files:
//
//   finger   where the screen is touched ((any-pointer: coarse)) and always on a wall, every tappable thing of the
//            view is at least 44 px each way with 8 px between neighbours and its words never under 12 px, in one
//            place (FINGER_RULES), in the view's own sheet; a list's lines one target each, no gap between
//   steady   where the wide bar does not fit in ONE row at a finger's sizes it takes its narrow form (Full screen's
//            words only where it fits with them): decided once the view is on the page, on a size, at the house's
//            worst (longest floor name, Explode, the longer words), never on a floor stepped, with room to spare to
//            go back; a mouse's bar as it always was, nothing measured; a scene row shares the width
//   screen   How it works says what a press does on this screen (its tap choices, its floors, its bar), no link
//            off a wall, and goes with the wall's idle fade and going home
//   words    ⇕ says Explode, the Roof button says Roof: Auto or Roof: Off by how it is set, the full-screen button
//            says Full screen (a word where there is room, always its label), the narrow bar's floor says its name
//            (its number gone, its count giving way first), ☰ says Controls
//   help     How it works: every gesture by thing, the screen's own lines (touch, mouse, a wall), from Views ▾ and
//            from the ⋯ list's foot, a wall's too; ✕, Got it, Escape and a tap elsewhere close it, nothing left
//            listening; under every panel opened after it; counted by where from and the screen
//   wall     on a wall the ⋯ list keeps a one-line note under the lines that change what a tap does and those whose
//            name doesn't say what they do; a line that waits on another says so, and a wall keeps that too
//   close    the Motion chip's colour key closes with Escape and a tap elsewhere; a sensor's reading is said in the
//            view's own note, placed over the bar
//   first    a first visit: the flat Atlas's one-time tip waits while the 3D view shows (one at a time, and the
//            view's foot stays on the screen); the 3D card goes at a tap elsewhere
//   bar      each bottom-bar button is counted by one word
//
// usage: live_aboard_readable.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...], lists: {...} }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { installStubGL } from "./stub_gl.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_readable.mjs <www/padspan-ha dir>"); process.exit(2); }
shim.install();
// The shim's tree, with the real DOM's moves: a node appended or inserted leaves its old parent, and one removed has none.
{
  const NP = globalThis.Node.prototype, ap = NP.appendChild, ib = NP.insertBefore, rc = NP.removeChild;
  const leave = (c) => { const p = c && c.parentNode; if (p && p.children) { const i = p.children.indexOf(c); if (i >= 0) p.children.splice(i, 1); } };
  NP.appendChild = function(c){ leave(c); return ap.call(this, c); };
  NP.insertBefore = function(c, ref){ leave(c); return ib.call(this, c, ref); };
  NP.removeChild = function(c){ const r = rc.call(this, c); if (c && c.parentNode === this) c.parentNode = null; return r; };
  NP.remove = function(){ if (this.parentNode) this.parentNode.removeChild(this); };
}
const lists = { window: {}, document: {} };
const listen = (key) => ({
  add: (t, fn) => { (lists[key][t] ||= []).push(fn); },
  remove: (t, fn) => { lists[key][t] = (lists[key][t] || []).filter(f => f !== fn); },
});
const W = listen("window"), Dc = listen("document");
globalThis.addEventListener = W.add; globalThis.removeEventListener = W.remove;
document.addEventListener = Dc.add; document.removeEventListener = Dc.remove;
const fire = (key, type, e) => { for (const fn of [...(lists[key][type] || [])]) fn({ type, ...e }); };
const count = (type) => (lists.window[type] || []).length;
installStubGL();
let clockOff = 0;
const clockAt = performance.now();
performance.now = () => clockAt + clockOff;
const shimRaf = globalThis.requestAnimationFrame;
globalThis.requestAnimationFrame = (fn) => shimRaf(() => fn(performance.now()));
// The screen's pointers, as a test sets them: "touch", "mouse" or both.
let pointers = "mouse";
globalThis.matchMedia = (q) => ({ matches: q === "(any-pointer: coarse)" ? /touch/.test(pointers) : q === "(any-pointer: fine)" ? /mouse/.test(pointers)
  : q === "(pointer: coarse)" ? pointers === "touch" : false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });

const LA = await import(pathToFileURL(join(WWW, "views", "live_aboard.js")).href);
const SHOW = await import(pathToFileURL(join(WWW, "views", "live_aboard_show.js")).href);
const MOTION = await import(pathToFileURL(join(WWW, "views", "live_aboard_motion.js")).href);
const HOUSE = await import(pathToFileURL(join(WWW, "views", "live_aboard_house.js")).href);
const LM = await import(pathToFileURL(join(WWW, "views", "lights_map.js")).href);
const U = await import(pathToFileURL(join(WWW, "views", "live_aboard_use.js")).href);

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => {
  try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; }
};
const settle = async (rounds = 14) => { await shim.flush(rounds); await new Promise(r => globalThis._realSetTimeout(r, 0)); };

// ── the house: two floors, two lights, a sensor ─────────────────────────────
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = {
  floors: [{ id: "basement", name: "Basement" }, { id: "main", name: "Main" }],
  room_geometry_m: { Rec: rect("basement", 0, 0, 6, 5), "Living room": rect("main", 0, 0, 4.5, 5), Den: rect("main", 4.6, 0, 9, 5) },
  rf_barriers_m: [],
  light_positions_m: { "light.den": { x_m: 6, y_m: 1, floor_id: "main" }, "light.hall": { x_m: 2, y_m: 1, floor_id: "main" },
                       "sensor.den_temp": { x_m: 6, y_m: 4, floor_id: "main" } },
};
const LBE = {
  "light.den": { entity_id: "light.den", friendly_name: "Den light", state: "on", brightness: 200, shape: "pendant" },
  "light.hall": { entity_id: "light.hall", friendly_name: "Hall light", state: "off", shape: "pot" },
  "sensor.den_temp": { entity_id: "sensor.den_temp", code: "T1", friendly_name: "Den temperature", isTemp: true, state: "21.5", temperature: 21.5,
                       device_class: "temperature", unit_of_measurement: "°C", last_changed: new Date().toISOString() },
};
const api = { toast(){}, toggle(){}, openRoom(){}, openFloor(){}, openControls(){}, openActivity(){}, controlsFor: () => null, lightsByEid: LBE, hass: null };
const DAY = { "sun.sun": { entity_id: "sun.sun", state: "above_horizon", attributes: { azimuth: 160, elevation: 40 } } };
const store = new Map();
const prefs = { get: (k) => store.get(k) ?? null, set: (k, v) => store.set(k, String(v)) };
const sent = [];
const steps = (over = {}) => ({ names: ["Basement", "Main"], zs: ["0", "1"], at: 1, all: true, go: () => {}, counts: [{ on: 0, motion: 0 }, { on: 3, motion: 0 }], ...over });
const P = (over = {}) => ({ model: MODEL, floors: MODEL.floors, lightsByEid: LBE, hidden: new Set(), topFloorIds: null, quality: "low",
  telemetry: (w) => sent.push(w), onTouch: () => {}, states: DAY, config: {}, bearing: 0, saveNorth: async () => true, useApi: () => api,
  haStartedMs: 0, load: async () => ({ data: {} }), edit: null, mapOnly: true, floorSteps: steps(), prefs, ...over });
const host = document.createElement("padspan-lights-app");
const shadow = document.createElement("#shadow-root");
shadow.host = host;
document.body.appendChild(host);
host.appendChild(shadow);
function card(slot, over){
  const c = document.createElement("div"), stage = document.createElement("div");
  c.appendChild(stage);
  const content = shadow.children.find(n => n.className === "content") || shadow.appendChild(Object.assign(document.createElement("div"), { className: "content" }));
  content.replaceChildren(c);
  return slot.attach(stage, P(over));
}
function inTree(n, top){ for (let x = n; x; x = x.parentNode) if (x === top) return true; return false; }
function rooted(slot){ const el = slot.element; if (el && !el.getRootNode) el.getRootNode = () => (inTree(el, shadow) ? shadow : el); return el; }
const S = (slot) => slot._state();
const click = (b) => b.dispatchEvent({ type: "click", detail: 1, stopPropagation() {}, preventDefault() {} });
const btnByText = (root, t) => root.querySelectorAll("button").find(b => b.textContent === t) || null;
async function newSlot(key, over, opts = {}){
  if (!opts.fresh) { store.set("explode", "0"); store.set("hint_seen", "1"); }
  const slot = LA.liveAboardSlot(key);
  card(slot, over);
  rooted(slot);
  card(slot, over);
  await settle(30);
  if (!opts.bare && S(slot).screen.bare) { click(slot.element.querySelector(".la3d-solo")); await settle(2); }
  return slot;
}
const sheet = (slot) => slot.element.querySelectorAll("style").map(s => s.textContent).join("\n");

// ── finger ──────────────────────────────────────────────────────────────────
// The rules as written, for each scope: {selector: declarations}.
function rulesIn(css, scope){
  const out = {};
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m;
  while ((m = re.exec(css))) for (const sel of m[1].split(",")) { const s = sel.trim(); if (s.startsWith(scope + " ") || s.startsWith(scope + ".")) (out[s] ||= []).push(m[2]); }
  return out;
}
const px = (decl, prop) => {
  const m = new RegExp(`(?:^|;)\\s*${prop}\\s*:\\s*([^;]+)`).exec(decl);
  if (!m) return null;
  const v = m[1].trim(), c = /^calc\((\d+(?:\.\d+)?)px \* var\(--la3d-k,1\)\)$/.exec(v), p = /^(\d+(?:\.\d+)?)px$/.exec(v);
  return c ? Number(c[1]) : p ? Number(p[1]) : null;
};
const TAPS = [".la3d-bar .lv-zoomseg button", ".la3d-rchips button", ".la3d-mchip button", ".la3d-pchip button",
  ".la3d-where .la3d-wstep button", ".la3d-show .la3d-sx", ".la3d-where .la3d-wx", ".la3d-card button.la3d-cardx", ".la3d-tagcard .la3d-cardx",
  ".la3d-show .la3d-slink", ".la3d-north button", ".la3d-solo"];
// Lines as wide as their list or card: their height counts.
const ROWS = [".la3d-menu button", ".la3d-show .la3d-stick", ".la3d-tagcard .la3d-cbtns button", ".la3d-card button", ".la3d-where .la3d-wcopy", ".la3d-where a",
  ".la3d-toast button", ".la3d-corner", ".la3d-ftag", ".la3d-walkstop"];
const GAPS = [".la3d-bar .lv-zoomseg", ".la3d-bar .la3d-side", ".la3d-bar", ".la3d-chiprow", ".la3d-mchip", ".la3d-pchip", ".la3d-rchips",
  ".la3d-where .la3d-wstep", ".la3d-tagcard .la3d-cbtns", ".la3d-menu .la3d-mrow"];
await tryCase("finger: touch and a wall get 44 px targets 8 px apart, in one place", async () => {
  const css = LA.FINGER_CSS || "";
  const touch = (/@media \(any-pointer:coarse\)\{([\s\S]*?)\n\}/.exec(css) || [])[1] || "";
  const res = {};
  for (const [name, block, scope] of [["touch", touch, ".la3d"], ["wall", css.slice(css.indexOf(":host([data-wall]) .la3d{")), ":host([data-wall]) .la3d"]]) {
    const R = rulesIn(block, scope), get = (sel, prop) => Math.max(-1, ...(R[`${scope} ${sel}`] || []).map(d => px(d, prop) ?? -1));
    res[name] = {
      small: TAPS.filter(s => get(s, "min-height") < 44 && get(s, "height") < 44).concat(TAPS.filter(s => get(s, "min-width") < 44)),
      rows: ROWS.filter(s => get(s, "min-height") < 44),
      gaps: GAPS.filter(s => get(s, "gap") < 8),
      fonts: Object.entries(R).flatMap(([s, ds]) => ds.map(d => px(d, "font-size")).filter(v => v !== null && v < 12).map(v => [s, v])),
    };
  }
  const slot = await newSlot("rd-finger");
  const own = sheet(slot).includes(css) && css.length > 200;
  LA.releaseLiveAboardSlot("rd-finger");
  check("finger: touch and a wall get 44 px targets 8 px apart, in one place",
    LA.FINGER === 44 && LA.FINGER_GAP === 8 && touch.length > 200 && own && css.includes(":host([data-wall]) .la3d{--la3d-k:var(--wall-ctl,var(--wall-ui,1))}")
    && ["touch", "wall"].every(k => !res[k].small.length && !res[k].rows.length && !res[k].gaps.length && !res[k].fonts.length), { res, own });
});
// The bar's form, laid out as a browser would (the shim has no layout): a button is as wide as the words it shows
// (7 px a letter, 24 px of padding), a segment the sum of its buttons and 8 px gaps, and what the CSS hides has no width:
// the narrow form's menus in the wide form and the wide form's buttons in the narrow one, anything display none, a
// mouse's short words where it is touched and its longer ones with a mouse, the Roof's words by its aria-pressed, Full
// screen's words without la3d-fullw. The bar is `room` px wide; each read of a box is counted.
const lay = { room: 1200, reads: 0 };
function fakeLayout(slot){
  const el = slot.element, bar = el.querySelector(".la3d-bar");
  const touchy = () => /touch/.test(pointers) || host.hasAttribute("data-wall");
  const shown = (n) => {
    if (!n || n.style.display === "none") return false;
    const nb = el.classList.contains("la3d-nbar"), c = n.classList;
    if (!c) return true;
    if ((c.contains("la3d-n") && !nb) || (c.contains("la3d-w") && nb)) return false;
    if (c.contains("la3d-sh")) return !touchy();
    if (c.contains("la3d-wd")) return touchy();
    if (c.contains("la3d-fullt")) return el.classList.contains("la3d-fullw");
    const roof = n.parentNode && n.parentNode.hasAttribute && n.parentNode.hasAttribute("data-la3d-roof");
    if (roof && (c.contains("la3d-ron") || c.contains("la3d-roff"))) {
      if (!touchy()) return false;
      return c.contains("la3d-roff") === (n.parentNode.getAttribute("aria-pressed") === "false");
    }
    return true;
  };
  const words = (n) => (!shown(n) ? "" : n.children && n.children.length ? n.children.map(words).join("") : (n.textContent || ""));
  const width = (n) => {
    if (!shown(n)) return 0;
    if (n.localName === "button") return words(n).length * 7 + 24;
    const kids = (n.children || []).map(width).filter(x => x > 0);
    return kids.reduce((a, x) => a + x, 0) + Math.max(0, kids.length - 1) * 8;
  };
  const box = (w) => ({ x: 0, y: 0, left: 0, top: 0, right: w, bottom: 44, width: w, height: w ? 44 : 0 });
  const sides = bar.children.filter(n => n.classList.contains("la3d-side"));
  bar.getBoundingClientRect = () => { lay.reads++; return box(lay.room); };
  for (const sd of sides) for (const k of sd.children) {
    k.getBoundingClientRect = () => box(width(k));
    for (const b of k.querySelectorAll("button")) b.getBoundingClientRect = () => box(width(b));
  }
  const tw = () => bar.querySelector(".la3d-fullt");
  const wordBox = () => { const t = tw(); if (t) t.getBoundingClientRect = () => box(shown(t) ? t.textContent.length * 7 : 0); };
  wordBox();
  // What the bar needs as it shows now, in one row.
  const need = () => { wordBox(); return sides.reduce((a, sd) => { const kids = sd.children.map(width).filter(x => x > 0); return a + kids.reduce((p, x) => p + x, 0) + Math.max(0, kids.length - 1) * 8; }, 0) + 8; };
  return { need, wordBox };
}
const formOf = (el) => (el.classList.contains("la3d-nbar") ? "narrow" : "wide") + (el.classList.contains("la3d-fullw") ? "+words" : "");
const STEPS3 = { names: ["Basement", "Main", "Upper"], zs: ["0", "1", "2"] };
// attach at a size: the view laid out (on the page) at width w, its bar `room` wide.
function at(slot, w, room, over){ slot.element.clientWidth = w; slot.element.clientHeight = 600; lay.room = room; return card(slot, over); }
await tryCase("steady: attached off the page, nothing is decided until it is on it", async () => {
  pointers = "touch";
  const slot = await newSlot("rd-off", { floorSteps: steps(STEPS3) });
  const el = slot.element, L = fakeLayout(slot);
  el.classList.remove("la3d-nbar"); el.classList.remove("la3d-fullw");
  // Off the page (the Atlas rebuilds its card off the page): no width, nothing to measure.
  el.isConnected = false; el.clientWidth = 0; lay.room = 0;
  card(slot, { floorSteps: steps(STEPS3) });
  const off = formOf(el);
  // On the page, laid out: decided, and kept.
  el.isConnected = true; L.wordBox();
  at(slot, 1300, 1200, { floorSteps: steps(STEPS3) });
  const on = formOf(el), need = L.need();
  delete el.isConnected;
  LA.releaseLiveAboardSlot("rd-off");
  pointers = "mouse";
  check("steady: attached off the page, nothing is decided until it is on it", off === "wide" && on.startsWith("wide") && need <= 1200, { off, on, need });
});
// Every floor and All on a wall, a tablet and a 1366 px mouse laptop: one row, one form throughout.
await tryCase("steady: stepping every floor and All keeps one form and one row", async () => {
  const res = {};
  for (const [name, ptr, wall, w, room] of [["wall", "mouse", true, 1220, 1200], ["tablet", "touch", false, 1100, 1080], ["laptop", "mouse", false, 1032, 1012]]) {
    pointers = ptr;
    if (wall) host.setAttribute("data-wall", "");
    const key = `rd-steady-${name}`;
    const slot = await newSlot(key, { floorSteps: steps({ ...STEPS3, at: 1, all: false }), kiosk: wall });
    const el = slot.element, L = fakeLayout(slot);
    at(slot, w + 1, room, { floorSteps: steps({ ...STEPS3, at: 1, all: false }), kiosk: wall });   // a size: decided
    const forms = [], rows = [], reads0 = lay.reads;
    for (const st of [{ at: 0, all: false }, { at: 1, all: false }, { at: 2, all: false }, { at: 2, all: true }, { at: 0, all: false }]) {
      at(slot, w + 1, room, { floorSteps: steps({ ...STEPS3, ...st }), kiosk: wall });
      forms.push(formOf(el));
      rows.push(el.classList.contains("la3d-nbar") || L.need() <= room ? 1 : 2);
    }
    res[name] = { forms, rows, measured: lay.reads - reads0 };
    LA.releaseLiveAboardSlot(key);
    host.removeAttribute("data-wall");
  }
  pointers = "mouse";
  const same = (f) => f.every(x => x === f[0]);
  check("steady: stepping every floor and All keeps one form and one row",
    same(res.wall.forms) && same(res.tablet.forms) && res.wall.rows.every(r => r === 1) && res.tablet.rows.every(r => r === 1)
    && res.wall.forms[0] !== undefined && res.tablet.forms[0] !== undefined
    && res.wall.measured === 0 && res.tablet.measured === 0
    // A mouse's bar is as it always was: the wide form, no words, nothing measured.
    && res.laptop.forms.every(f => f === "wide") && res.laptop.measured === 0, res);
});
await tryCase("steady: measured at the house's worst, a resize across the edge and back does not flap", async () => {
  pointers = "touch";
  const slot = await newSlot("rd-edge", { floorSteps: steps({ ...STEPS3, names: ["A", "Main", "A much longer floor name"], at: 1, all: false }) });
  const el = slot.element, L = fakeLayout(slot);
  const over = { floorSteps: steps({ ...STEPS3, names: ["A", "Main", "A much longer floor name"], at: 1, all: false }) };
  let w = 1400;
  const formAt = (room) => { at(slot, ++w, room, over); return formOf(el); };
  // Find the edge from above: the first room where the wide form gives way.
  let edge = null;
  formAt(1600);
  for (let r = 1600; r > 300; r -= 2) if (formAt(r).startsWith("narrow")) { edge = r; break; }
  // Its need on "Main" alone is less than the edge: the worst case (the long name, Explode, the longer words) decided.
  const needMain = L.need();
  const nearAbove = formAt(edge + 10), wellAbove = formAt(edge + 60), backBelow = formAt(edge - 2);
  LA.releaseLiveAboardSlot("rd-edge");
  pointers = "mouse";
  check("steady: measured at the house's worst, a resize across the edge and back does not flap",
    edge !== null && needMain < edge && nearAbove.startsWith("narrow") && wellAbove.startsWith("wide") && backBelow.startsWith("narrow"),
    { edge, needMain, nearAbove, wellAbove, backBelow });
});
await tryCase("steady: a scene row and the narrow form share the view's width", async () => {
  const slot = await newSlot("rd-scene");
  const css = sheet(slot);
  LA.releaseLiveAboardSlot("rd-scene");
  check("steady: a scene row and the narrow form share the view's width",
    css.includes(".la3d.la3d-nbar .la3d-bar.psc-has{flex-wrap:wrap}") && /\.la3d \.la3d-bar \.la3d-side\{flex-wrap:nowrap\}/.test(LA.FINGER_CSS), null);
});

// ── words ───────────────────────────────────────────────────────────────────
await tryCase("words: Explode, Roof's state, Full screen and the narrow floor's name say what they are", async () => {
  const slot = await newSlot("rd-words");
  const el = slot.element, css = sheet(slot);
  const floorBtns = el.querySelector(".la3d-floor").querySelectorAll("button");
  const roof = el.querySelector("[data-la3d-roof]");
  const roofWords = roof ? [roof.querySelector(".la3d-ron"), roof.querySelector(".la3d-roff")].map(n => n && n.textContent) : null;
  const pressed = roof ? roof.getAttribute("aria-pressed") : null;
  const full = el.querySelector("[data-la3d-full]").querySelector("button");
  const solo = el.querySelector(".la3d-solo");
  const res = {
    // A mouse's short words and a finger's longer ones (the CSS shows one or the other).
    explode: floorBtns[4] && [(floorBtns[4].querySelector(".la3d-sh") || {}).textContent, (floorBtns[4].querySelector(".la3d-wd") || {}).textContent],
    roofShort: roof && (roof.querySelector(".la3d-sh") || {}).textContent, roofWords, pressed,
    roofCss: css.includes(".la3d .la3d-wd,.la3d [data-la3d-roof] .la3d-ron,.la3d [data-la3d-roof] .la3d-roff{display:none}")
      && css.includes('.la3d [data-la3d-roof]:not([aria-pressed="false"]) .la3d-ron,.la3d [data-la3d-roof][aria-pressed="false"] .la3d-roff{display:inline}')
      && css.includes(".la3d .la3d-sh{display:none}") && css.includes(".la3d .la3d-wd{display:inline}"),
    full: full && [full.getAttribute("aria-label"), full.title, (full.querySelector(".la3d-fullt") || {}).textContent],
    fullCss: css.includes(".la3d:not(.la3d-fullw) .la3d-fullt{display:none}"),
    // The narrow bar: the badge gives way to the name; the count shrinks first; the old rule that hid the name is gone.
    narrowName: css.includes(".la3d.la3d-nbar .la3d-floor .la3d-fname .la3d-fb{display:none}") && !css.includes(":has(.la3d-fb) .la3d-fn{display:none}")
      && css.includes(".la3d.la3d-nbar .la3d-floor .la3d-fname .lv-dot:not(:empty){flex:0 1000 auto;min-width:0;overflow:hidden}"),
    nameText: floorBtns[1] && floorBtns[1].querySelector(".la3d-fn") && floorBtns[1].querySelector(".la3d-fn").textContent,
    solo: solo && [(solo.querySelector(".la3d-solot") || {}).textContent, solo.getAttribute("aria-label")],
    soloKids: solo ? solo.children.length : 0,
  };
  // Set Off: the button says so (its aria-pressed, which picks its words).
  click(roof);
  res.pressedOff = roof.getAttribute("aria-pressed");
  click(roof);
  LA.releaseLiveAboardSlot("rd-words");
  check("words: Explode, Roof's state, Full screen and the narrow floor's name say what they are",
    JSON.stringify(res.explode) === JSON.stringify(["⇕", "⇕ Explode"]) && res.roofShort === "Roof" && JSON.stringify(res.roofWords) === JSON.stringify(["Roof: Auto", "Roof: Off"]) && res.pressed === "true"
    && res.pressedOff === "false" && res.roofCss && !!res.full && ["Full screen", "Only the map"].includes(res.full[0]), res);
  check("words: the full-screen button's words beside its icon, its label always; the narrow floor shows its name; ☰ says Controls",
    res.full && res.full[0] === res.full[1] && res.full[2] === res.full[0] && res.fullCss && res.narrowName && res.nameText === "Main"
    && res.solo && res.solo[0] === "Controls" && res.solo[1] === "Show the controls", res);
});

// The wide bar's floor button with a mouse is as it always was (re-check B4): in the view's own sheet, every rule that
// reaches the floor's name, its dot or its badge is either one the bar always had or scoped to the narrow form; and a
// dot never shrinks unless it holds a count.
await tryCase("words: with a mouse the wide bar's floor button is as it always was, its motion dot round", async () => {
  const slot = await newSlot("rd-dot");
  const base = slot.element.querySelector("style").textContent.split(LA.FINGER_CSS)[0];
  LA.releaseLiveAboardSlot("rd-dot");
  const ALWAYS = [".la3d .la3d-floor .la3d-fname{min-width:64px;text-align:center;color:#e2e8f0}",
    ".la3d .la3d-floor .la3d-fname{display:inline-flex;align-items:center;justify-content:center;gap:5px}",
    ".la3d .la3d-fn{min-width:0;overflow:hidden;text-overflow:ellipsis}", ".la3d .lv-dot{display:inline-block;flex:none;box-sizing:border-box}"];
  const rules = base.split("\n").map(l => l.trim()).filter(l => /^[^/*].*\{/.test(l) && /la3d-fname|lv-dot|la3d-fb|la3d-fn\b/.test(l.split("{")[0]) && !/la3d-menu/.test(l.split("{")[0]));
  const loose = rules.filter(l => !ALWAYS.includes(l) && !/^\.la3d\.la3d-nbar /.test(l) && !/^\.la3d \.la3d-fb,\.la3d-menu \.la3d-fb\{/.test(l));
  const shrink = rules.filter(l => /lv-dot[^{]*\{[^}]*flex:0 1000/.test(l));
  check("words: with a mouse the wide bar's floor button is as it always was, its motion dot round",
    ALWAYS.every(r => base.includes(r)) && !loose.length && shrink.length === 1 && /\.la3d\.la3d-nbar [^{]*\.lv-dot:not\(:empty\)\{/.test(shrink[0]), { loose, shrink });
});

// ── help ────────────────────────────────────────────────────────────────────
const helpOf = (slot) => slot.element.querySelector(".la3d-card");
const linesOf = (c) => (c ? c.querySelectorAll("li").map(li => li.textContent) : []);
await tryCase("help: from Views ▾ on a touch screen, every gesture by thing, touch lines only", async () => {
  pointers = "touch"; sent.length = 0;
  const slot = await newSlot("rd-help-touch");
  const k0 = count("keydown"), p0 = count("pointerdown");
  click(btnByText(slot.element, "Views ▾"));
  const menu = slot.element.querySelector(".la3d-menu");
  const how = menu && menu.querySelectorAll("button").find(b => b.hasAttribute("data-la3d-howto"));
  if (how) click(how);
  const c = helpOf(slot), lines = linesOf(c), text = lines.join("\n");
  const things = ["A light", "A room", "A floor", "A person or tag", "A motion sensor", "The compass", "The house", "Walk", "Zooming in"];
  const res = { kind: c && c.getAttribute("data-la3d-help"), things: things.filter(t => !c || !c.querySelectorAll(".la3d-hthing").some(s => s.textContent === t)),
                touch: /One finger turns it, two fingers move it, pinch to zoom/.test(text), mouse: /wheel|right drag|PgUp/.test(text),
                dim: /hold, then drag up or down, to dim it/.test(text), figure: /Hold a person for their figure/.test(text),
                compass: /Drag round it to try another north\. Hold for Where your house is/.test(text), controls: /☰ Controls brings them back/.test(text),
                sent: sent.filter(w => w.startsWith("house3d_help")) };
  // ✕ closes it; nothing is left listening.
  const x = c && c.querySelector(".la3d-cardx");
  if (x) click(x);
  res.closedX = !helpOf(slot) && count("keydown") === k0 && count("pointerdown") === p0;
  LA.releaseLiveAboardSlot("rd-help-touch");
  pointers = "mouse";
  check("help: from Views ▾ on a touch screen, every gesture by thing, touch lines only",
    !!how && res.kind === "touch" && !res.things.length && res.touch && !res.mouse && res.dim && res.figure && res.compass && res.controls
    && JSON.stringify(res.sent) === JSON.stringify(["house3d_help:views:touch"]) && res.closedX, res);
});
await tryCase("help: from the ⋯ list's foot with a mouse, the mouse and key lines; Escape and a tap elsewhere close it", async () => {
  pointers = "mouse"; sent.length = 0;
  const slot = await newSlot("rd-help-mouse");
  const more = slot.element.querySelector("[data-la3d-more]");
  click(more);
  const foot = slot.element.querySelector(".la3d-sfoot");
  const how = foot && foot.querySelectorAll("button").find(b => b.hasAttribute("data-la3d-howto"));
  if (how) click(how);
  const c = helpOf(slot), text = linesOf(c).join("\n");
  const res = { listClosed: !slot.element.querySelector(".la3d-show"), kind: c && c.getAttribute("data-la3d-help"),
                mouse: /Drag to turn it, right drag \(or Shift and drag\) to move it, the wheel zooms/.test(text), keys: /PgUp and PgDn change the floor/.test(text),
                touch: /One finger/.test(text), sent: sent.filter(w => w.startsWith("house3d_help")) };
  // A press inside it leaves it; Escape closes it.
  fire("window", "pointerdown", { composedPath: () => [c, slot.element] });
  res.insideStays = !!helpOf(slot);
  fire("window", "keydown", { key: "Escape" });
  res.escCloses = !helpOf(slot);
  // Again, then a tap anywhere else.
  click(more);
  const how2 = slot.element.querySelector(".la3d-sfoot").querySelectorAll("button").find(b => b.hasAttribute("data-la3d-howto"));
  click(how2);
  const again = !!helpOf(slot);
  fire("window", "pointerdown", { composedPath: () => [slot.element] });
  res.tapCloses = again && !helpOf(slot);
  res.sent = sent.filter(w => w.startsWith("house3d_help"));
  LA.releaseLiveAboardSlot("rd-help-mouse");
  check("help: from the ⋯ list's foot with a mouse, the mouse and key lines; Escape and a tap elsewhere close it",
    !!how && res.listClosed && res.kind === "mouse" && res.mouse && res.keys && !res.touch && res.insideStays && res.escCloses && res.tapCloses
    && JSON.stringify(res.sent) === JSON.stringify(["house3d_help:show:mouse", "house3d_help:show:mouse"]), res);
});
await tryCase("help: on a wall the ⋯ list's foot has it too, with the touch lines and no figure", async () => {
  pointers = "mouse"; sent.length = 0;                 // a wall is a touch screen whatever the browser says
  host.setAttribute("data-wall", "");
  const slot = await newSlot("rd-help-wall", { kiosk: true });
  click(slot.element.querySelector("[data-la3d-more]"));
  const how = slot.element.querySelector(".la3d-sfoot").querySelectorAll("button").find(b => b.hasAttribute("data-la3d-howto"));
  if (how) click(how);
  const c = helpOf(slot), text = linesOf(c).join("\n");
  const res = { kind: c && c.getAttribute("data-la3d-help"), touch: /One finger/.test(text), mouse: /wheel/.test(text), figure: /figure/.test(text),
                robovac: /The robovac/.test(text), sent: sent.filter(w => w.startsWith("house3d_help")) };
  LA.releaseLiveAboardSlot("rd-help-wall");
  host.removeAttribute("data-wall");
  // A house with a robovac (the host offers its button's line): its line.
  const r = await newSlot("rd-help-robovac", { roomLines: ["robot_button"] });
  click(btnByText(r.element, "Views ▾"));
  click(r.element.querySelector(".la3d-menu").querySelectorAll("button").find(b => b.hasAttribute("data-la3d-howto")));
  res.robovacThere = /The robovac: Hold it for its card\./.test(linesOf(helpOf(r)).join("\n").replace(/^(.*?)(Hold)/m, "$1$2"))
    || helpOf(r).querySelectorAll(".la3d-hthing").some(s => s.textContent === "The robovac");
  LA.releaseLiveAboardSlot("rd-help-robovac");
  check("help: on a wall the ⋯ list's foot has it too, with the touch lines and no figure",
    !!how && res.kind === "wall" && res.touch && !res.mouse && !res.figure && !res.robovac && res.robovacThere
    && JSON.stringify(res.sent) === JSON.stringify(["house3d_help:show:wall"]), res);
});
await tryCase("help: under every panel opened after it", async () => {
  const slot = await newSlot("rd-help-z");
  const css = sheet(slot);
  const z = (sel) => { const m = new RegExp(`(?:^|\\n)${sel.replace(/[.$]/g, "\\$&")}\\{[^}]*?z-index:(\\d+)`).exec(css); return m ? Number(m[1]) : null; };
  // The Where card's sheet comes with the card: its z-index read from its file.
  const res = { card: z(".la3d-card"), menu: z(".la3d-menu"), show: z(".la3d-show"), room: z(".la3d-room") };
  LA.releaseLiveAboardSlot("rd-help-z");
  check("help: under every panel opened after it", res.card !== null && res.card < res.menu && res.card < res.show && res.card <= res.room, res);
});

// ── wall ────────────────────────────────────────────────────────────────────
await tryCase("wall: the ⋯ list keeps one line under what changes a tap and what its name doesn't say; a line that waits says so", async () => {
  host.setAttribute("data-wall", "");
  store.set("show_rd-wall", JSON.stringify({ light_buttons: true, room_switch: true, light_taps: false }));
  const slot = await newSlot("rd-wall", { kiosk: true });
  click(slot.element.querySelector("[data-la3d-more]"));
  const box = slot.element.querySelector(".la3d-show");
  const note = (key) => { const r = box.querySelector(`[data-show="${key}"]`); const n = r && r.querySelector(".la3d-snote"); return n ? [n.textContent, n.classList.contains("la3d-swall")] : null; };
  const res = { light_taps: note("light_taps"), light_buttons: note("light_buttons"), room_switch: note("room_switch"), edgecut: note("edgecut"),
                codes: note("codes"), scan_furniture: note("scan_furniture"), glow: note("glow"),
                css: sheet(slot).includes(":host([data-wall]) .la3d-show .la3d-snote{display:none}\n:host([data-wall]) .la3d-show .la3d-snote.la3d-swall{display:block}") };
  LA.releaseLiveAboardSlot("rd-wall");
  host.removeAttribute("data-wall");
  // Off a wall: the full hint, as before, and the waiting note.
  store.set("show_rd-desk", JSON.stringify({ light_buttons: true, light_taps: false }));
  const d = await newSlot("rd-desk");
  click(d.element.querySelector("[data-la3d-more]"));
  const dbox = d.element.querySelector(".la3d-show");
  const dn = (key) => { const r = dbox.querySelector(`[data-show="${key}"]`); const n = r && r.querySelector(".la3d-snote"); return n ? [n.textContent, n.classList.contains("la3d-swall")] : null; };
  res.desk = { light_taps: dn("light_taps"), light_buttons: dn("light_buttons") };
  LA.releaseLiveAboardSlot("rd-desk");
  // The flat Map's list (the same dropdown) keeps Puzzle pieces' line on a wall.
  const root = document.createElement("div");
  host.setAttribute("data-wall", "");
  root.getRootNode = () => shadow;
  const groups = SHOW.rowsOf(SHOW.resolveShown({}, {}), {});
  const menu = SHOW.createShowMenu({ root, guard: (f) => f, rows: () => groups.map(g => ({ ...g, rows: g.rows.filter(r => r.key === "puzzle") })).filter(g => g.rows.length),
    changed: () => false, toggle() {}, setup() {}, go() {}, canGo: () => false, reset() {} });
  menu.open();
  const pz = root.querySelector('[data-show="puzzle"]'), pzn = pz && pz.querySelector(".la3d-snote");
  res.puzzle = pzn ? [pzn.textContent, pzn.classList.contains("la3d-swall")] : null;
  res.flatHowto = !root.querySelector("[data-la3d-howto]");          // a host that hands no howto: no button
  menu.dispose();
  host.removeAttribute("data-wall");
  const waits = "Comes back with Tap a light to switch it";
  check("wall: the ⋯ list keeps one line under what changes a tap and what its name doesn't say; a line that waits says so",
    res.css && JSON.stringify(res.light_taps) === JSON.stringify(["Off: a tap switches no light here", true])
    && JSON.stringify(res.light_buttons) === JSON.stringify([waits, true]) && JSON.stringify(res.room_switch) === JSON.stringify([waits, true])
    && JSON.stringify(res.edgecut) === JSON.stringify(["The rooms fill the screen edge to edge", true])
    && JSON.stringify(res.codes) === JSON.stringify(["The small code chips beside devices", true])
    && res.scan_furniture && res.scan_furniture[1] === true && res.glow && res.glow[1] === false
    && JSON.stringify(res.puzzle) === JSON.stringify(["The floors fitted together to fill the screen", true]) && res.flatHowto
    && res.desk.light_taps && res.desk.light_taps[1] === false && /Here and on the flat Map/.test(res.desk.light_taps[0])
    && JSON.stringify(res.desk.light_buttons) === JSON.stringify([waits, true]), res);
});

// Lines in a list are full-width targets: 44 px tall, with no gap above and below (the 8 px is for small targets side
// by side), and the wall's ⋯ list in five columns, so it is no longer than it was before the finger sizes.
await tryCase("wall: a list's lines are one target each, with no gap between them; the wall's ⋯ list in five columns", async () => {
  const css = LA.FINGER_CSS;
  const slot = await newSlot("rd-rows");
  click(slot.element.querySelector("[data-la3d-more]"));
  const showCss = sheet(slot);
  LA.releaseLiveAboardSlot("rd-rows");
  const decl = (sel) => (rulesIn(css.slice(0, css.indexOf("\n}")), ".la3d")[`.la3d ${sel}`] || []).join(";");
  const res = { menu: decl(".la3d-menu"), menuBtn: decl(".la3d-menu button"), srow: decl(".la3d-show .la3d-srow"), stick: decl(".la3d-show .la3d-stick"),
                five: showCss.includes(":host([data-wall]) .la3d-show .la3d-sbody{columns:5 210px}") };
  check("wall: a list's lines are one target each, with no gap between them; the wall's ⋯ list in five columns",
    !/gap/.test(res.menu) && /min-height:44px/.test(res.menuBtn) && !/margin-bottom/.test(res.srow) && /min-height:44px/.test(res.stick) && res.five, res);
});

// ── close ───────────────────────────────────────────────────────────────────
await tryCase("close: the Motion chip's colour key closes with Escape and a tap elsewhere", async () => {
  const root = document.createElement("div");
  const chip = MOTION.createMotionChip({ root, fly() {} });
  chip.update([{ eid: "binary_sensor.den", name: "Den", color: "#f00", words: "now" }]);
  const info = root.querySelector(".la3d-minfo"), key = root.querySelector(".la3d-mkey");
  const k0 = count("keydown"), p0 = count("pointerdown");
  click(info);
  const opened = !key.hidden;
  fire("window", "pointerdown", { composedPath: () => [key, root] });
  const insideStays = !key.hidden;
  fire("window", "keydown", { key: "Escape" });
  const esc = key.hidden;
  click(info);
  fire("window", "pointerdown", { composedPath: () => [root] });
  const away = key.hidden;
  click(info);
  fire("window", "pointerdown", { composedPath: () => [info, root] });   // its own ⓘ: its click shuts it
  const viaInfo = !key.hidden;
  click(info);
  const shut = key.hidden && count("keydown") === k0 && count("pointerdown") === p0;
  chip.dispose();
  check("close: the Motion chip's colour key closes with Escape and a tap elsewhere", opened && insideStays && esc && away && viaInfo && shut,
    { opened, insideStays, esc, away, viaInfo, shut });
});
await tryCase("close: a sensor's reading is said in the view's own note, never the panel's", async () => {
  const STATES = { "sensor.hall_temp": { entity_id: "sensor.hall_temp", state: "21", attributes: { friendly_name: "Hall temp", device_class: "temperature", unit_of_measurement: "°C" } },
                   "binary_sensor.hall_motion": { entity_id: "binary_sensor.hall_motion", state: "on", attributes: { friendly_name: "Hall motion", device_class: "motion" } },
                   "light.plain": { entity_id: "light.plain", state: "off", attributes: { friendly_name: "Plain", supported_color_modes: ["onoff"] } } };
  const lights = LM.gatherLights(STATES, {}, {}, "pro", {}, {}, {}, {}, Date.now());
  const lbe = Object.fromEntries(lights.map(l => [l.entity_id, l]));
  const log = [];
  const a = { hass: { states: STATES }, lightsByEid: lbe, controlsFor: () => false, toggle: (e) => { log.push(["toggle", e]); return true; },
              openControls() {}, openActivity: (e) => log.push(["activity", e]), toast: (m) => log.push(["panel toast", m]) };
  const said = [];
  let aim = null;
  const root = document.createElement("div");
  const use = U.createUseSurface({ root, pick: () => aim, screenOf: () => ({ x: 40, y: 50 }), api: () => a, frame() {}, cursor() {}, said: (t) => said.push(t) });
  const ev = (type, t) => ({ type, button: 0, pointerType: "touch", pointerId: 7, clientX: 100, clientY: 100, timeStamp: t, stopPropagation() {}, preventDefault() {} });
  const tap = async (eid) => { aim = { hit: { kind: "device", key: "device:" + eid, eid, label: eid }, under: [] }; const t0 = performance.now(); use.down(ev("pointerdown", t0)); use.up(ev("pointerup", t0 + 60)); await new Promise(r => globalThis._realSetTimeout(r, 5)); };
  await tap("sensor.hall_temp");
  await tap("binary_sensor.hall_motion");
  await tap("light.plain");
  const res = { said, log, want: [LM.readoutOf(a.hass, "sensor.hall_temp"), LM.readoutOf(a.hass, "binary_sensor.hall_motion")] };
  check("close: a sensor's reading is said in the view's own note, never the panel's",
    JSON.stringify(said) === JSON.stringify(res.want) && /21/.test(said[0] || "") && JSON.stringify(log) === JSON.stringify([["toggle", "light.plain"]]), res);
});
await tryCase("close: the view's note sits over the bar, never on the floor stepper", async () => {
  const slot = await newSlot("rd-toast");
  const el = slot.element, bar = el.querySelector(".la3d-bar");
  el.getBoundingClientRect = () => ({ x: 0, y: 0, left: 0, top: 0, right: 1200, bottom: 600, width: 1200, height: 600 });
  bar.getBoundingClientRect = () => ({ x: 10, y: 470, left: 10, top: 470, right: 1190, bottom: 590, width: 1180, height: 120 });   // a scene row over the buttons
  click(btnByText(el, "Views ▾"));
  click(btnByText(el, "Save this view"));
  const t = el.querySelector(".la3d-toast");
  const res = { bottom: t && t.style.bottom };
  LA.releaseLiveAboardSlot("rd-toast");
  check("close: the view's note sits over the bar, never on the floor stepper", res.bottom === "140px", res);
});

// ── first ───────────────────────────────────────────────────────────────────
await tryCase("first: the flat Atlas's one-time tip waits while the 3D view shows; the 3D card goes at a tap elsewhere", async () => {
  store.clear();
  const slot = await newSlot("rd-first", undefined, { fresh: true, bare: true });
  const css = sheet(slot);
  const res = { coach: /\.lv-coach\{display:none\}/.test(css), card: !!helpOf(slot), bare: S(slot).screen.bare,
                solo: (slot.element.querySelector(".la3d-solo").querySelector(".la3d-solot") || {}).textContent };
  // A first touch on the house: the card goes, not yet seen (it opened by itself); the next visit has it again, and
  // closed on purpose (Got it) it is seen.
  fire("window", "pointerdown", { composedPath: () => [slot.element] });
  res.gone = !helpOf(slot) && store.get("hint_seen") !== "1";
  LA.releaseLiveAboardSlot("rd-first");
  const again = await newSlot("rd-first2", undefined, { fresh: true, bare: true });
  res.again = !!helpOf(again);
  if (res.again) click(btnByText(helpOf(again), "Got it"));
  res.seen = store.get("hint_seen") === "1";
  LA.releaseLiveAboardSlot("rd-first2");
  check("first: the flat Atlas's one-time tip waits while the 3D view shows; the 3D card goes at a tap elsewhere",
    res.coach && res.card && res.bare && res.solo === "Controls" && res.gone && res.again && res.seen, res);
});

// ── this screen ─────────────────────────────────────────────────────────────
// How it works says what a press does on THIS screen: its ⋯ choices for taps, the floors it has, the bar it shows.
const helpLines = async (key, over, opts = {}) => {
  pointers = opts.pointers || "mouse";
  if (opts.show) store.set(`show_${key}`, JSON.stringify(opts.show)); else store.delete(`show_${key}`);
  if (opts.wall) host.setAttribute("data-wall", "");
  const slot = await newSlot(key, over);
  if (opts.width) { slot.element.clientWidth = opts.width; card(slot, over); }
  click(slot.element.querySelector("[data-la3d-more]"));
  click(slot.element.querySelector(".la3d-sfoot").querySelectorAll("button").find(b => b.hasAttribute("data-la3d-howto")));
  const c = helpOf(slot);
  const lines = {};
  for (const li of c ? c.querySelectorAll("li") : []) { const th = li.querySelector(".la3d-hthing"); lines[th ? th.textContent : "-"] = li.textContent.slice(th ? th.textContent.length + 1 : 0); }
  const out = { lines, guide: !!(c && c.querySelector(".la3d-guide")), slot, c };
  return out;
};
const done = (key) => { LA.releaseLiveAboardSlot(key); host.removeAttribute("data-wall"); pointers = "mouse"; };
await tryCase("screen: the light and room lines follow this screen's tap choices", async () => {
  const res = {};
  for (const [name, show] of [["plain", null], ["off", { light_taps: false }], ["buttons", { light_buttons: true }], ["rooms", { room_switch: true }]]) {
    const key = `rd-taps-${name}`, h = await helpLines(key, undefined, { show });
    res[name] = { light: h.lines["A light"], room: h.lines["A room"] };
    done(key);
  }
  check("screen: the light and room lines follow this screen's tap choices",
    /^Tap to switch it\./.test(res.plain.light) && /Double tap its floor/.test(res.plain.room)
    && /^Taps switch no light on this screen/.test(res.off.light)
    && /^Tap its round button/.test(res.buttons.light) && /away from the buttons/.test(res.buttons.room)
    && /whole room's lights together/.test(res.rooms.light) && /^Tap its floor: all its lights on or off/.test(res.rooms.room), res);
});
await tryCase("screen: keys only with floors, All where the bar has it, both ways to walk on a touch screen with a mouse", async () => {
  const one = await helpLines("rd-onefloor", { floorSteps: null });
  const res = { oneKeys: "Keys" in one.lines, oneFloor: "A floor" in one.lines };
  done("rd-onefloor");
  const narrowH = await helpLines("rd-narrowhelp", undefined, { pointers: "touch", width: 400 });
  res.narrowFloor = narrowH.lines["A floor"];
  done("rd-narrowhelp");
  const both = await helpLines("rd-bothwalk", undefined, { pointers: "touch mouse" });
  res.walk = both.lines["Walk"];
  done("rd-bothwalk");
  check("screen: keys only with floors, All where the bar has it, both ways to walk on a touch screen with a mouse",
    !res.oneKeys && !res.oneFloor && /All is in View ▾/.test(res.narrowFloor || "") && /drag the stick, or W A S D or the arrows/.test(res.walk || ""), res);
});
await tryCase("screen: on a wall no link leads off the page, and the card goes with the wall's idle fade and going home", async () => {
  // A stand-in for the page's MutationObserver: the card's watch on data-wall-active, fired by hand.
  const watchers = [];
  const MO = globalThis.MutationObserver;
  globalThis.MutationObserver = class { constructor(fn){ this.fn = fn; } observe(n, o){ watchers.push(this); this.n = n; this.o = o; } disconnect(){ const i = watchers.indexOf(this); if (i >= 0) watchers.splice(i, 1); } };
  host.setAttribute("data-wall-active", "");
  const w = await helpLines("rd-wallhelp", { kiosk: true }, { wall: true });
  const res = { guide: w.guide, watch: watchers.length === 1 && watchers[0].o && JSON.stringify(watchers[0].o.attributeFilter) === JSON.stringify(["data-wall-active"]) };
  host.removeAttribute("data-wall-active");
  for (const m of [...watchers]) m.fn([]);
  res.fade = !helpOf(w.slot) && !watchers.length;
  // Going home (Views ▾ → Home view: the view's closeAll) closes it too.
  click(w.slot.element.querySelector(".la3d-sfoot") ? w.slot.element.querySelector("[data-la3d-more]") : w.slot.element.querySelector("[data-la3d-more]"));
  click(w.slot.element.querySelector(".la3d-sfoot").querySelectorAll("button").find(b => b.hasAttribute("data-la3d-howto")));
  const reopened = !!helpOf(w.slot);
  click(btnByText(w.slot.element, "Views ▾"));
  const home = w.slot.element.querySelector(".la3d-menu") && w.slot.element.querySelector(".la3d-menu").querySelectorAll("button").find(b => b.textContent === "Home view");
  if (home) click(home);
  res.home = reopened && !!home && !helpOf(w.slot);
  done("rd-wallhelp");
  globalThis.MutationObserver = MO;
  // Off a wall the guide link is there.
  const d = await helpLines("rd-deskhelp");
  res.deskGuide = d.guide;
  done("rd-deskhelp");
  check("screen: on a wall no link leads off the page, and the card goes with the wall's idle fade and going home",
    !res.guide && res.watch && res.fade && res.home && res.deskGuide, res);
});

// ── bar ─────────────────────────────────────────────────────────────────────
await tryCase("bar: each bottom-bar button is counted by its one word", async () => {
  sent.length = 0;
  const slot = await newSlot("rd-bar");
  const words = [];
  const bar = slot.element.querySelector(".la3d-bar");
  const segs = bar.children.filter(n => n.classList.contains("la3d-side")).flatMap(s => s.children);
  const walkSeg = segs.find(n => n.hasAttribute("data-la3d-walk"));
  for (const b of segs.filter(n => n !== walkSeg).flatMap(n => n.querySelectorAll("button"))) {
    const before = sent.length;
    try { click(b); } catch (_) { /* a press that needs more of the page */ }
    await settle(2);
    for (const w of sent.slice(before)) if (w.startsWith("house3d_bar:")) words.push(w.slice("house3d_bar:".length));
    fire("window", "keydown", { key: "Escape" });
  }
  const walk = walkSeg ? walkSeg.querySelector("button") : null;
  if (walk) { const before = sent.length; try { click(walk); } catch (_) { /* */ } for (const w of sent.slice(before)) if (w.startsWith("house3d_bar:")) words.push(w.slice(12)); }
  LA.releaseLiveAboardSlot("rd-bar");
  const all = HOUSE.BAR_WORDS || [];
  check("bar: each bottom-bar button is counted by its one word",
    all.length === 21 && all.every(w => words.includes(w)) && words.every(w => all.includes(w)), { words, all });
});

process.stdout.write(JSON.stringify({ cases, failures, lists: { bar: HOUSE.BAR_WORDS || [], helpFrom: HOUSE.HELP_FROM || [], helpScreens: HOUSE.HELP_SCREENS || [] } }) + "\n",
  () => process.exit(0));
