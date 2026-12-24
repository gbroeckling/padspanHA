// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard readable and reachable on touch (the interface review, 2026-12-24, step 1: nothing moves), run for real
// under the DOM shim with a stub GL (tests/js/stub_gl.mjs), views/live_aboard.js and its files:
//
//   finger   where the screen is touched ((any-pointer: coarse)) and always on a wall, every tappable thing of the
//            view is at least 44 px each way with 8 px between neighbours and its words never under 12 px, in one
//            place (FINGER_RULES), in the view's own sheet; where the wide bar no longer fits at those sizes it takes
//            its narrow form, and Full screen's words show only where it fits with them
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
const GAPS = [".la3d-bar .lv-zoomseg", ".la3d-bar .la3d-side", ".la3d-bar", ".la3d-menu", ".la3d-chiprow", ".la3d-mchip", ".la3d-pchip", ".la3d-rchips",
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
// Where the wide bar does not fit at the screen's sizes, it takes its narrow form; Full screen's words only with room.
await tryCase("finger: the bar's form follows what fits, not the width", async () => {
  const slot = await newSlot("rd-fit");
  const el = slot.element, bar = el.querySelector(".la3d-bar");
  const sides = bar.children.filter(n => n.classList.contains("la3d-side"));
  const word = bar.querySelector(".la3d-fullt");
  // Laid out as a browser would: what the wide form hides (the narrow form's menus, Furnish's 3D | Plan, anything
  // display none) has no width; the full-screen button's words their own.
  const lay = (w, room, each, wordW) => {
    el.clientWidth = w;
    bar.clientWidth = room;
    for (const s of sides) for (const k of s.children) k.offsetWidth = k.classList.contains("la3d-n") || k.style.display === "none" ? 0 : each;
    const tw = bar.querySelector(".la3d-fullt");
    if (tw) tw.offsetWidth = wordW;
  };
  const formAt = (w, room, each, wordW) => { lay(w, room, each, wordW); card(slot); return { nbar: el.classList.contains("la3d-nbar"), word: el.classList.contains("la3d-fullw") }; };
  // left: walls, floor; right: walk, angles, views, full: 6 pieces of 150 px (the word inside the last), 4 gaps of 8 and
  // one between the sides: 940 px, 874 without the word (60 and its 6 px gap).
  const roomy = formAt(1300, 1200, 150, 60);          // room for it all
  const noWord = formAt(1301, 900, 150, 60);          // 874 fits, 940 does not: the word goes, the wide bar stays
  const tight = formAt(1302, 860, 150, 60);           // not even 874: the narrow form, on a wide screen
  const narrowScreen = formAt(500, 1200, 10, 0);      // under 560 px: narrow whatever fits
  const st = S(slot).screen;
  LA.releaseLiveAboardSlot("rd-fit");
  check("finger: the bar's form follows what fits, not the width",
    !!word && !roomy.nbar && roomy.word && !noWord.nbar && !noWord.word && tight.nbar && !tight.word && narrowScreen.nbar && !narrowScreen.word,
    { roomy, noWord, tight, narrowScreen, st: { narrow: st.narrow } });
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
    explode: floorBtns[4] && floorBtns[4].textContent, roofWords, pressed,
    roofCss: /\[data-la3d-roof\] \.la3d-roff,\.la3d \[data-la3d-roof\]\[aria-pressed="false"\] \.la3d-ron\{display:none\}/.test(css)
      && /\[data-la3d-roof\]\[aria-pressed="false"\] \.la3d-roff\{display:inline\}/.test(css),
    full: full && [full.getAttribute("aria-label"), full.title, (full.querySelector(".la3d-fullt") || {}).textContent],
    fullCss: css.includes(".la3d:not(.la3d-fullw) .la3d-fullt{display:none}"),
    // The narrow bar: the badge gives way to the name; the count shrinks first; the old rule that hid the name is gone.
    narrowName: css.includes(".la3d.la3d-nbar .la3d-floor .la3d-fname .la3d-fb{display:none}") && !css.includes(":has(.la3d-fb) .la3d-fn{display:none}")
      && css.includes(".la3d .la3d-floor .la3d-fname .lv-dot{flex:0 1000 auto;min-width:0;overflow:hidden}"),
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
    res.explode === "⇕ Explode" && JSON.stringify(res.roofWords) === JSON.stringify(["Roof: Auto", "Roof: Off"]) && res.pressed === "true"
    && res.pressedOff === "false" && res.roofCss && !!res.full && ["Full screen", "Only the map"].includes(res.full[0]), res);
  check("words: the full-screen button's words beside its icon, its label always; the narrow floor shows its name; ☰ says Controls",
    res.full && res.full[0] === res.full[1] && res.full[2] === res.full[0] && res.fullCss && res.narrowName && res.nameText === "Main"
    && res.solo && res.solo[0] === "Controls" && res.solo[1] === "Show the controls", res);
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
  fire("window", "pointerdown", { composedPath: () => [slot.element] });
  res.gone = !helpOf(slot) && store.get("hint_seen") === "1";
  LA.releaseLiveAboardSlot("rd-first");
  check("first: the flat Atlas's one-time tip waits while the 3D view shows; the 3D card goes at a tap elsewhere",
    res.coach && res.card && res.bare && res.solo === "Controls" && res.gone, res);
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
