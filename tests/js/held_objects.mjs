// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A big Bluetooth crowd (#91): the live update leaves out strangers not heard
// for 15 minutes (objects.summary.held_old). views/held_objects.js asks for
// them once each time a screen that lists them opens: Objects and the
// Overview's All objects with their age slider past 15 minutes, Devices,
// Follow and Monitor's and Diagnostics' counts always. Drives the helper and
// those screens through: no request below 15 minutes or without held_old, one
// request per opening (none on the 5 s update), the answer listed once per key
// with its age grown, a stranger kept when it leaves the update only on the
// update's held_log, one the log says left taken out, a missed part of the log
// (the list kept, asked again), a failed answer, the slider let go past 15
// minutes and back, the panel's own poll following the log while nobody draws
// the screen and after a pause, and Presence's names and Monitor's Room
// Occupancy. Prints one JSON line for tests/test_big_crowd_panel.py.
import { pathToFileURL } from "node:url";
const ROOT = process.argv[2];
const { install } = await import(pathToFileURL(ROOT + "/tests/js/dom_shim.mjs").href);
install(globalThis);
// The answer's promise chain settles within one real turn of the event loop.
const flush = async () => { await new Promise(r => globalThis._realSetTimeout(r, 5)); await flush0(); };
const flush0 = async () => {};
// A node in the page is connected (the shim has no isConnected).
Object.defineProperty(globalThis.Node.prototype, "isConnected", {
  get() { let n = this; while (n.parentNode) n = n.parentNode; return n === document; },
});
const V = (n) => import(pathToFileURL(ROOT + "/custom_components/padspan_ha/www/padspan-ha/views/" + n).href);
const HELD = await V("held_objects.js"), OBJ = await V("objects.js"), OV = await V("overview.js"),
      DEV = await V("devices.js"), FOL = await V("follow.js"), DIAG = await V("diagnostics.js"), MON = await V("monitor.js");

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "id") n.id = v; else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) { if (c == null) continue; if (typeof c === "string" || typeof c === "number") n.appendChild(document.createTextNode(String(c))); else n.appendChild(c); }
  return n;
}
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const recorder = () => new Proxy(() => document.createElement("span"), {
  get: (t, k) => k === "then" ? undefined : (k === Symbol.toPrimitive || k === "toString") ? () => "" : recorder() });
const all = (n, out = []) => { if (!n) return out; out.push(n); for (const c of (n.children || [])) all(c, out); return out; };
const text = (n) => all(n).map(x => (x._text || "") + " " + Object.values(x.attributes || {}).join(" ")).join(" ");

const LIVE = { key: "ble:C4:00:00:00:00:01", address: "C4:00:00:00:00:01", kind: "ble", name: "C4:00:00:00:00:01", age_s: 60 };
const MINE = { key: "ble:C4:00:00:00:00:02", address: "C4:00:00:00:00:02", kind: "ble", name: "Keys", user_label: "Keys", identified: true, age_s: 7200 };
const OLD_A = { key: "ble:C4:5A:00:00:00:0A", address: "C4:5A:00:00:00:0A", kind: "ble", name: "C4:5A:00:00:00:0A", age_s: 7000, away: true, room: "", held_ts: 1.5e9 };
const OLD_B = { key: "ble:C4:5A:00:00:00:0B", address: "C4:5A:00:00:00:0B", kind: "ble", name: "C4:5A:00:00:00:0B", age_s: 4000, away: true, room: "", held_ts: 1.6e9 };
const LIVE_AGAIN = { ...LIVE, age_s: 850, held_ts: 1.7e9 };   // in the answer too ("about to be held"): the update's row wins
// The update's held_log (snapshot_builder._held_log): entries up to seq, the first one numbered from.
const LOG = (seq, events = [], epoch = "e1") => ({ epoch, seq, from: seq + 1 - events.length, events });
const objModel = (held, log = LOG(5)) => ({ list: [LIVE, MINE], summary: { total: 2 + held, identified: 1, unidentified: 1 + held, ble: 2 + held, entities: 0,
  ...(held ? { held_old: held, held_shown: held, held_since_ts: 1e9, held_log: log } : {}) } });

let now = 1_000_000;
Date.now = () => now;

const ANSWER = { list: [LIVE_AGAIN, OLD_B, OLD_A], log: { epoch: "e1", seq: 5 }, built_s_ago: 0 };   // newest held_ts first, as the server sorts
function makeCtx(model, extra = {}, answer = ANSWER) {
  const log = { calls: [], renders: 0, modals: [] };
  const state = {
    dataMode: "live", _dataModeKnown: true, view: "objects", complexity: "advanced",
    settings: { radio_map_enabled: true, telemetry_enabled: false }, followedAddrs: new Set(), timing: {}, wsCounts: {},
    roomTagMap: {}, model: { floors: [], areas: [] }, maps: [], _lostAndFound: {}, _lostAndFoundAt: now,
    live: { snapshot: { ble: { radios: [], advertisements: [], diag: { ok: true, errors: [] } }, objects: model } },
    ...extra,
  };
  const helpers = new Proxy({ el, esc, helpBtn: () => el("button", {}, "?"), radioShortId: () => "", isScanner: () => false,
    roomColor: () => "#fff", pill: (t) => el("span", {}, String(t ?? "")), HELP: {},
    awayTimeoutS: () => 300, isAway: (o, s) => typeof o.age_s === "number" && o.age_s > s },
    { get: (t, k) => k in t ? t[k] : recorder() });
  const actions = new Proxy({
    followedHas: () => false, renderRooms: () => { log.renders++; }, settingsSet: async () => ({}),
    wsCall: async (type, data) => {
      log.calls.push(type);
      if (type !== "padspan_ha/objects_held") return {};
      if (answer instanceof Error) throw answer;
      return JSON.parse(JSON.stringify(answer));   // a fresh answer, as off the wire
    },
    openModal: (title, body) => {
      empty();                                // one modal: the last opened replaces the one before
      document.body.appendChild(body);
      log.modals.push(body);
    },
    closeModal: () => empty(),
  }, { get: (t, k) => k in t ? t[k] : recorder() });
  const ctx = new Proxy({ hass: { states: {}, connection: { sendMessagePromise: async () => ({}) } }, state, helpers, actions, toast: () => {} },
    { get: (t, k) => k in t ? t[k] : recorder() });
  return { ctx, log };
}
// The panel's modal box emptied (panel.js _closeModal: innerHTML = ""): what was in it is out of the page.
function empty() { for (const c of document.body.children) c.parentNode = null; document.body.children.length = 0; }
const heldCalls = (log) => log.calls.filter(c => c === "padspan_ha/objects_held").length;
const count = (s, needle) => s.split(needle).length - 1;
const out = {};

// ── held_objects.js ──────────────────────────────────────────────────────────
{
  const m0 = objModel(0);
  const { ctx, log } = makeCtx(m0, { objAgeMax: 86400 });
  out.noHeldOld = { same: HELD.withHeld(ctx, m0) === m0 && HELD.withHeld(ctx, m0, null, { always: true }) === m0, calls: heldCalls(log) };

  const m = objModel(2);
  const low = makeCtx(m, { objAgeMax: 900 });
  out.slider15 = { same: HELD.withHeld(low.ctx, m) === m, calls: heldCalls(low.log) };

  const hi = makeCtx(m, { objAgeMax: 3600, _viewVisit: 1 });
  let loaded = 0;
  const first = HELD.withHeld(hi.ctx, m, () => { loaded++; });
  const again = HELD.withHeld(hi.ctx, m, () => { loaded++; });
  out.asking = { firstSame: first === m, againSame: again === m };
  await flush();
  now += 30000;
  const merged = HELD.withHeld(hi.ctx, m, () => { loaded++; });
  out.merged = {
    loaded, calls: heldCalls(hi.log), keys: merged.list.map(o => o.key), ages: merged.list.map(o => o.age_s),
    liveUntouched: m.list[0] === LIVE && m.list.length === 2, summarySame: merged.summary === m.summary,
  };
  // The answer's rows are its build's: aged from it (built_s_ago).
  const late = makeCtx(m, { objAgeMax: 3600 }, { ...ANSWER, list: [OLD_A], built_s_ago: 10 });
  HELD.withHeld(late.ctx, m); await flush();
  out.builtAgo = HELD.withHeld(late.ctx, m).list.map(o => o.age_s);
  // The 5 s update, again and again, ten minutes on: nothing more asked.
  for (let i = 0; i < 120; i++) { now += 5000; HELD.withHeld(hi.ctx, objModel(2, LOG(5)), () => { loaded++; }); }
  await flush();
  const sameOpening = heldCalls(hi.log);
  // The next opening of the screen asks again.
  hi.ctx.state._viewVisit = 2;
  HELD.withHeld(hi.ctx, m, () => { loaded++; });
  await flush();
  out.openings = { sameOpening, nextOpening: heldCalls(hi.log), loaded };

  // A stranger about to be held (held_ts) is kept once it leaves when the log
  // says it is held now; another about to be held that the log doesn't name
  // (the server let it go: absorbed, claimed, masked) isn't. One the log says
  // left the held ones goes.
  const leaving = { key: "ble:C4:5A:00:00:00:0D", address: "C4:5A:00:00:00:0D", kind: "ble", name: "x", age_s: 880, held_ts: 2e9 };
  const other = { key: "ble:C4:5A:00:00:00:0E", address: "C4:5A:00:00:00:0E", kind: "ble", name: "y", age_s: 880, held_ts: 2e9 };
  const sm = { ...m.summary, held_shown: 3 };
  HELD.withHeld(hi.ctx, { list: [LIVE, MINE, leaving, other], summary: { ...sm, held_log: LOG(5) } });
  now += 60000;
  const kept = HELD.withHeld(hi.ctx, { list: m.list, summary: { ...sm, held_log: LOG(6, [[leaving.key, 1]]) } });
  const k = kept.list.find(o => o.key === leaving.key);
  const left = HELD.withHeld(hi.ctx, { list: m.list, summary: { ...sm, held_log: LOG(7, [[leaving.key, 1], [OLD_B.key, 0]]) } });
  // The server lets it go by age (older than held_since_ts): it goes from the screen too.
  const gone = HELD.withHeld(hi.ctx, { list: m.list, summary: { ...sm, held_since_ts: 2e9 + 1, held_log: LOG(7, [[leaving.key, 1], [OLD_B.key, 0]]) } });
  out.leaving = { kept: !!k, age: k && Math.round(k.age_s), once: kept.list.filter(o => o.key === leaving.key).length,
    other: kept.list.some(o => o.key === other.key), leftGone: !left.list.some(o => o.key === OLD_B.key),
    leftKept: left.list.some(o => o.key === leaving.key), goneAfter: !gone.list.some(o => o.key === leaving.key),
    answerGone: !gone.list.some(o => o.key === OLD_A.key), watched: hi.ctx.state._heldObjects.watch.size };

  // One in the answer heard again (listed), then gone from the update without being
  // held (a merge took it, a mask): the answer's old copy doesn't come back. (bcprobe obj_stale)
  {
    const K = { key: "ble:K", kind: "ble", address: "K", age_s: 4000, held_ts: 1.5e9 };
    const O = { key: "ble:O", kind: "ble", address: "O", age_s: 5000, held_ts: 1.4e9 };
    const L = { key: "ble:L", kind: "ble", address: "L", age_s: 5 };
    const mk = (list, shownN) => ({ list, summary: { total: list.length + shownN, held_old: shownN, held_shown: shownN,
      held_since_ts: 1e9, held_log: LOG(5) } });
    const st = makeCtx(mk([L], 2), { objAgeMax: 14400 }, { list: [K, O], log: { epoch: "e1", seq: 5 }, built_s_ago: 0 });
    const keys = (mm) => HELD.withHeld(st.ctx, mm).list.map(o => o.key);
    HELD.withHeld(st.ctx, mk([L], 2)); await flush();
    const answerIn = keys(mk([L], 2));
    now += 5000;
    const heardAgain = keys(mk([L, { ...K, age_s: 3 }], 1));
    now += 5000;
    const absorbed = keys(mk([L], 1));
    now += 5000;
    out.objStale = { answerIn, heardAgain, absorbed, later: keys(mk([L], 1)) };
  }

  // Held now and no copy here (a label taken off an old device, a group formed again: it
  // never came through the 2-minute band): asked again, at most every 30 s.
  {
    const un = makeCtx(m, { objAgeMax: 3600 });
    HELD.withHeld(un.ctx, objModel(2, LOG(5))); await flush();
    now += 5000;
    HELD.withHeld(un.ctx, objModel(2, LOG(6, [["ble:unlabelled", 1]]))); await flush();
    const soon = heldCalls(un.log);
    now += 5000;
    HELD.withHeld(un.ctx, objModel(2, LOG(7, [["ble:unlabelled", 1], ["ble:regrouped", 1]]))); await flush();
    const againSoon = heldCalls(un.log);
    now += 31000;
    HELD.withHeld(un.ctx, objModel(2, LOG(8, [["ble:other", 1]]))); await flush();
    out.unseen = { soon, againSoon, later: heldCalls(un.log) };
  }

  // A missed part of the log (entries numbered past what the screen has seen,
  // or another run): what is here stays on screen and is asked for again (at
  // most every 30 s); that answer replaces it.
  for (const [name, log] of [["gap", LOG(20, [["ble:x", 0]])], ["epoch", LOG(5, [], "e2")]]) {
    const g = makeCtx(m, { objAgeMax: 3600 });
    HELD.withHeld(g.ctx, m); await flush();
    const had = HELD.withHeld(g.ctx, m).list.length;
    now += 5000;
    const kept = HELD.withHeld(g.ctx, objModel(2, log)).list.length;
    const callsSoon = heldCalls(g.log);
    g.ctx.actions.wsCall = async (type) => { g.log.calls.push(type); return { list: [OLD_A], log: { epoch: log.epoch, seq: log.seq }, built_s_ago: 0 }; };
    now += 26000;
    const asking = HELD.withHeld(g.ctx, objModel(2, log)).list.length;
    await flush();
    const after = HELD.withHeld(g.ctx, objModel(2, log)).list.map(o => o.key);
    for (let i = 0; i < 12; i++) { now += 5000; HELD.withHeld(g.ctx, objModel(2, log)); }
    await flush();
    out[name] = { had, kept, callsSoon, asking, after, calls: heldCalls(g.log) };
  }
  // An answer behind the update's log (one slower than the log's 30 s): asked again at most every
  // 30 s, never in a loop, the list shown throughout.
  {
    const g = makeCtx(m, { objAgeMax: 3600 });
    HELD.withHeld(g.ctx, m); await flush();
    for (let i = 0; i < 60; i++) { now += 1000; HELD.withHeld(g.ctx, objModel(2, LOG(20, [["ble:x", 0]]))); await flush(); }
    out.behind = { calls: heldCalls(g.log), shown: HELD.withHeld(g.ctx, objModel(2, LOG(20, [["ble:x", 0]]))).list.length };
  }
  // An answer slower than the log's 30 s (a big list on a slow link), ten minutes of updates and
  // nobody clicking: its own redraw doesn't ask again (the 30 s run from when it came in), so
  // no download after download.
  {
    const g = makeCtx(m, { objAgeMax: 3600 });
    let seq = 5;
    const waiting = [];
    const model = () => objModel(2, LOG(seq, [["ble:x" + seq, 0]]));
    g.ctx.actions.wsCall = (type) => {
      g.log.calls.push(type);
      const at = seq;
      return new Promise((res) => waiting.push({ due: now + 40000, res: () => res({ list: [OLD_A, OLD_B], log: { epoch: "e1", seq: at }, built_s_ago: 0 }) }));
    };
    g.ctx.actions.renderRooms = () => { g.log.renders++; HELD.withHeld(g.ctx, model()); };   // the view drawn again, as the panel does
    HELD.withHeld(g.ctx, model());
    for (let i = 0; i < 120; i++) {
      now += 5000; seq += 1;
      HELD.follow(g.ctx.state, model());
      for (const w of waiting.splice(0)) { if (w.due <= now) w.res(); else waiting.push(w); }
      await flush();
    }
    out.slow = { calls: heldCalls(g.log), renders: g.log.renders, shown: HELD.withHeld(g.ctx, model()).list.length };
  }

  const bad = makeCtx(m, { objAgeMax: 3600 }, new Error("not loaded"));
  let badLoaded = 0;
  const r1 = HELD.withHeld(bad.ctx, m, () => { badLoaded++; });
  await flush();
  const r2 = HELD.withHeld(bad.ctx, m, () => { badLoaded++; });
  await flush();
  const callsSoon = heldCalls(bad.log);
  now += 31000;
  HELD.withHeld(bad.ctx, m, () => {});
  await flush();
  out.failed = { same: r1 === m && r2 === m, loaded: badLoaded, callsSoon, callsLater: heldCalls(bad.log), count: HELD.totalCount(m, 2) };
  // No log (nothing held at the server then): not an answer, asked again later.
  const empty0 = makeCtx(m, { objAgeMax: 3600 }, { list: [], log: null });
  HELD.withHeld(empty0.ctx, m); await flush();
  out.noLog = { list: empty0.ctx.state._heldObjects.list, failed: empty0.ctx.state._heldObjects.failedAt > 0 };

  // A failure after an answer: the earlier opening's list isn't shown.
  const flip = makeCtx(m, { objAgeMax: 3600, _viewVisit: 1 });
  HELD.withHeld(flip.ctx, m); await flush();
  const withAnswer = HELD.withHeld(flip.ctx, m).list.length;
  flip.ctx.actions.wsCall = async () => { throw new Error("down"); };
  flip.ctx.state._viewVisit = 2;
  HELD.withHeld(flip.ctx, m); await flush();
  out.failedLater = { withAnswer, after: HELD.withHeld(flip.ctx, m).list.length };

  // Two openings while one answer is on its way: both drawn again with it, one request.
  const two = makeCtx(m, { objAgeMax: 3600 });
  let a1 = 0, a2 = 0;
  HELD.withHeld(two.ctx, m, () => { a1++; }, { opening: "list:1" });
  HELD.withHeld(two.ctx, m, () => { a2++; }, { opening: "scanner:1" });
  await flush();
  HELD.withHeld(two.ctx, m, () => { a2++; }, { opening: "scanner:1" });
  await flush();
  out.inFlight = { a1, a2, calls: heldCalls(two.log) };

  // A day of updates every 5 s on a street: a stranger leaving for the held ones each update (the
  // log names it), another leaving that it doesn't name, the server holding 300 and letting the
  // oldest go (held_since_ts): never more than that on the screen, kept or watched.
  // Every hour one held stranger is heard again (listed) and held again, and a second
  // opening's answer comes in.
  const day = makeCtx(m, { objAgeMax: 3600 }, { list: [], log: { epoch: "e1", seq: 0 } });
  HELD.withHeld(day.ctx, objModel(2, LOG(0))); await flush();
  let maxShown = 0, maxKept = 0, maxWatch = 0, lastShown = 0, once = true, backOnce = true;
  const t0 = now, recent = [];
  let seqD = 0;
  for (let i = 0; i < 17280; i++) {
    now += 5000;
    const ts = 2e9 + i * 5;                                // its row's time (server seconds)
    const band = { key: "ble:C4:77:" + i, address: "x" + i, kind: "ble", age_s: 850, held_ts: ts };
    const gone = { key: "ble:12:77:" + i, address: "y" + i, kind: "ble", age_s: 850, held_ts: ts };
    const list = [LIVE, MINE, band, gone];
    if (i) { recent.push(["ble:C4:77:" + (i - 1), 1]); seqD++; }
    const backKey = (d) => "ble:C4:77:" + (i - 100 - d);
    if (i % 720 === 360) list.push({ key: backKey(0), address: "x", kind: "ble", age_s: 3, held_ts: 2e9 + i * 5 });     // heard again
    if (i % 720 === 361) list.push({ key: backKey(1), address: "x", kind: "ble", age_s: 850, held_ts: 2e9 + i * 5 });   // about to be held
    if (i % 720 === 362) { recent.push([backKey(2), 1]); seqD++; }                                                   // held again
    while (recent.length > 6) recent.shift();                  // the server's last 30 s
    const sm = { ...m.summary, held_shown: 300, held_since_ts: ts - 300 * 5, held_log: LOG(seqD, recent.slice()) };
    if (i % 720 === 700) {                                     // a second opening
      day.ctx.state._viewVisit = (day.ctx.state._viewVisit || 0) + 1;
      const held = [];
      for (let k = i - 1; k > i - 200; k--) held.push({ key: "ble:C4:77:" + k, address: "x" + k, kind: "ble", age_s: 900 + (i - 1 - k) * 5, held_ts: 2e9 + k * 5 });
      day.ctx.actions.wsCall = async (type) => { day.log.calls.push(type); return { list: held, log: { epoch: "e1", seq: seqD }, built_s_ago: 0 }; };
    }
    const shown = HELD.withHeld(day.ctx, { list, summary: sm });
    if (i % 720 === 700) await flush();
    const keys = shown.list.map(o => o.key);
    if (new Set(keys).size !== keys.length) once = false;
    if (i % 720 === 363 && keys.filter(k => k === backKey(3)).length !== 1) backOnce = false;
    lastShown = shown.list.length;
    maxShown = Math.max(maxShown, lastShown);
    maxKept = Math.max(maxKept, day.ctx.state._heldObjects.kept.size);
    maxWatch = Math.max(maxWatch, day.ctx.state._heldObjects.watch.size);
  }
  out.day = { maxShown, maxKept, maxWatch, lastShown, once, backOnce, hours: Math.round((now - t0) / 3600000),
    calls: heldCalls(day.log) };
}

// ── The Objects view ─────────────────────────────────────────────────────────
{
  const m = objModel(2);
  const { ctx, log } = makeCtx(m);                       // the slider never set: 4 hours
  const d1 = OBJ.render(ctx);
  const s1 = text(d1);
  await flush();
  const d2 = OBJ.render(ctx);
  const s2 = text(d2);
  const slider = all(d2).find(n => n.getAttribute && n.getAttribute("type") === "range");
  const r0 = log.renders;
  slider.value = "1";                                  // 5 min
  slider.dispatchEvent({ type: "input" });
  slider.dispatchEvent({ type: "change" });
  const afterDown = log.renders - r0;
  const s3 = text(OBJ.render(ctx));
  const callsLow = heldCalls(log);
  const slider3 = all(OBJ.render(ctx)).find(n => n.getAttribute && n.getAttribute("type") === "range");
  const r1 = log.renders;
  slider3.value = "4";                                 // 4 hours
  slider3.dispatchEvent({ type: "input" });
  slider3.dispatchEvent({ type: "change" });
  out.objects = {
    defaultMax: ctx.state.objAgeMax, callsAfterFirst: heldCalls(log), renderedOnLoad: r0 >= 1,
    first: { a: count(s1, OLD_A.address) > 0, live: count(s1, LIVE.address) > 0 },
    loaded: { a: s2.includes(OLD_A.address), b: s2.includes(OLD_B.address), live: s2.includes(LIVE.address), mine: s2.includes("Keys"),
      rows: all(d2).filter(n => n.tagName === "TR" && n.getAttribute("data-age") != null).length,
      rowsFirst: all(d1).filter(n => n.tagName === "TR" && n.getAttribute("data-age") != null).length },
    down: { renders: afterDown, a: s3.includes(OLD_A.address), calls: callsLow },
    up: { renders: log.renders - r1 },
  };
}

// ── The Overview's "All objects" list ────────────────────────────────────────
{
  const m = objModel(2);
  const { ctx, log } = makeCtx(m, { view: "overview", objAgeMax: 604800 });
  const page = OV.render(ctx);
  const btn = all(page).find(n => n.tagName === "BUTTON" && (n.textContent || "").trim() === "All objects");
  btn.dispatchEvent({ type: "click", stopPropagation() {}, preventDefault() {} });
  const firstBody = log.modals[log.modals.length - 1];
  const search = all(firstBody).find(n => n.tagName === "INPUT" && n.getAttribute("type") === "text");
  search.value = "c4:5a";                              // typed while the answer is on its way
  await flush();
  const second = log.modals[log.modals.length - 1];
  const s2 = text(second);
  const search2 = all(second).find(n => n.tagName === "INPUT" && n.getAttribute("type") === "text");
  const rows2 = all(second).filter(n => n.tagName === "TR" && n.getAttribute("data-age") != null).length;
  const slider = all(second).find(n => n.getAttribute && n.getAttribute("type") === "range");
  const opened = log.modals.length;
  slider.value = "0";                                  // 5 min
  slider.dispatchEvent({ type: "input" });
  slider.dispatchEvent({ type: "change" });
  const third = log.modals[log.modals.length - 1];
  const rows3 = all(third).filter(n => n.tagName === "TR" && n.getAttribute("data-age") != null).length;
  const callsOneOpening = heldCalls(log);
  ctx.actions.closeModal();
  ctx.state.objAgeMax = 604800;
  btn.dispatchEvent({ type: "click", stopPropagation() {}, preventDefault() {} });   // opened again
  await flush();
  // Closed before an answer lands: nothing opens again.
  const c2 = makeCtx(objModel(2), { view: "overview", objAgeMax: 604800 });
  const p2 = OV.render(c2.ctx);
  all(p2).find(n => n.tagName === "BUTTON" && (n.textContent || "").trim() === "All objects")
    .dispatchEvent({ type: "click", stopPropagation() {}, preventDefault() {} });
  const n2 = c2.log.modals.length;
  c2.ctx.actions.closeModal();
  await flush();
  out.overview = {
    firstRows: all(firstBody).filter(n => n.tagName === "TR" && n.getAttribute("data-age") != null).length,
    reopened: opened >= 2, rows2, a: s2.includes(OLD_A.address), b: s2.includes(OLD_B.address),
    kept: search2 && search2.value,
    sliderReopened: log.modals.length >= opened + 1, rows3, callsOneOpening, callsTwoOpenings: heldCalls(log),
    closedStays: c2.log.modals.length === n2,
  };
}

// ── Screens that list every device: Devices, Follow's picker; and the counts ──
{
  const m = objModel(2);
  const dev = makeCtx(m, { view: "devices", _devicesTab: "all" });
  const d1 = text(DEV.render(dev.ctx));
  await flush();
  const d2 = text(DEV.render(dev.ctx));
  DEV.render(dev.ctx);
  const fol = makeCtx(m, { view: "follow", followAddr: OLD_A.address });   // a held stranger chosen
  const f1 = text(FOL.render(fol.ctx));
  await flush();
  const f2 = text(FOL.render(fol.ctx));
  const diag = makeCtx(m, { view: "diagnostics", version: "x", buildId: "x", status: {}, versionInfo: {} });
  let diagText = "";
  try { diagText = all(DIAG.render(diag.ctx)).find(n => n.tagName === "TEXTAREA").value; } catch (e) { diagText = "THREW " + e; }
  const mon = makeCtx(m, { view: "monitor", _monitorTab: "zones" });
  mon.ctx.state.live.snapshot.rooms_discovered = [];
  let monText = "";
  try { monText = text(MON.render(mon.ctx)); } catch (e) { monText = "THREW " + e; }
  out.lists = {
    devices: { before: d1.includes(OLD_A.address), after: d2.includes(OLD_A.address) && d2.includes(OLD_B.address), calls: heldCalls(dev.log), renders: dev.log.renders },
    follow: { before: f1.includes("No tag selected"), after: !f2.includes("No tag selected") && f2.includes(OLD_A.address), calls: heldCalls(fol.log) },
    diagnostics: { total: /1 of 4 devices/.test(diagText), threw: diagText.startsWith("THREW") ? diagText.slice(0, 300) : "" },
    monitor: { total: /\b4 objects/.test(monText), threw: monText.startsWith("THREW") ? monText.slice(0, 300) : "" },
  };
}
// ── The adverts: panel.js _mergeHeldAds, scannerStatus, and status_dot's heardSources ──
const { readFileSync } = await import("node:fs");
const src = readFileSync(ROOT + "/custom_components/padspan_ha/www/padspan-ha/panel.js", "utf8").replace(/\r\n/g, "\n");
const lift = (head) => {
  const a = src.indexOf(head);
  let depth = 0, end = -1;
  for (let j = src.indexOf("{", a); j < src.length; j++) { if (src[j] === "{") depth++; else if (src[j] === "}") { depth--; if (!depth) { end = j + 1; break; } } }
  return src.slice(a, end);
};
const views = src.match(/const HELD_AD_VIEWS = (new Set\([^)]*\));/)[1];
const leavingS = Number(src.match(/const HELD_AD_LEAVING_S = (\d+);/)[1]);
// The panel's poll (_getLiveSnapshot: every update, Live mode) and what it does with the held adverts.
const Panel = new Function("HELD_AD_VIEWS", "HELD_AD_LEAVING_S", "HELD_OBJECTS", "SAMPLE_SNAPSHOT",
  `return class { ${lift("\n  async _getLiveSnapshot(opts){")} ${lift("\n  _mergeHeldAds(){")} };`)(eval(views), leavingS, HELD, {});
{
  const scannerStatus = new Function("t", `${lift("function scannerStatus(radio, ads){")}; return scannerStatus;`)((s) => s);
  const SD = await V("status_dot.js");
  const ad = (address, source, age_s) => ({ address, source, age_s, rssi: -70 });
  const HELD_ADS = [ad("C4:00:00:00:00:01", "s1", 5), ad("C4:5A:00:00:00:0A", "s2", 4000), ad("C4:5A:00:00:00:0B", "s1", 7000)];
  const ALOG = (seq, events = [], epoch = "a1") => ({ epoch, seq, from: seq + 1 - events.length, events });
  // The server's clock (seconds) is the page's here: held_at, held_since_ts and an answer's now.
  const srv = () => now / 1000;
  const wire = (x) => JSON.parse(JSON.stringify(x));      // a fresh answer, as off the wire
  const answerOf = (ads, seq = 3) => ({ advertisements: ads, log: { epoch: "a1", seq }, now: srv() });
  let calls = [], renders = 0, answer = () => answerOf(HELD_ADS);
  const panel = (ask = () => answer()) => {
    const p = new Panel();
    p._callWS = async (m) => { calls.push(m.type); const a = ask(); if (a instanceof Error) throw a; return wire(a); };
    p._scheduleRender = () => { renders++; };
    p._visitView = "bluetooth";
    return p;
  };
  // An update: its adverts, held_ads of them held, the oldest heard oldest_s ago, its log.
  const snapOf = (extra = {}, ads = null, oldest_s = 7000) => ({ ble: { radios: [{ source: "s1" }, { source: "s2", held_ads: true }],
    advertisements: ads || [ad("C4:00:00:00:00:01", "s1", 5), ad("C4:00:00:00:00:02", "s1", 2000)], held_ads: 2,
    held_at: srv(), held_since_ts: srv() - oldest_s, held_log: ALOG(3), ...extra } });
  const shown = (p) => p.state.live.snapshot.ble.advertisements.map(a => a.address);
  const p = panel();
  p.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf() } };
  p._mergeHeldAds();
  const before = p.state.live.snapshot.ble.advertisements.length;
  await flush();
  const merged = p.state.live.snapshot.ble.advertisements.map(a => ({ ...a }));
  // Updates every 5 s for ten minutes: none asks again; each gets the held ones back.
  let polls = 0;
  for (let i = 0; i < 120; i++) { now += 5000; p.state.live.snapshot = snapOf({}, null, 7000 + (i + 1) * 5); p._mergeHeldAds(); polls += p.state.live.snapshot.ble.advertisements.length === 4 ? 1 : 0; }
  const last = p.state.live.snapshot.ble.advertisements.map(a => ({ ...a }));
  // The server lets the oldest go (heard before held_since_ts, one held): it goes from the screen.
  p.state.live.snapshot = snapOf({ held_ads: 1 }, null, 4700); p._mergeHeldAds();
  const cut = p.state.live.snapshot.ble.advertisements.map(a => a.address + "|" + a.source);
  // An update older than the answer (served from the cache: its oldest heard earlier, by
  // its own clock): nothing the server still holds is let go.
  const stale = snapOf({}, null, 4700 - 30);
  stale.ble.held_at -= 30; stale.ble.held_since_ts -= 30;
  p.state.live.snapshot = stale; p._mergeHeldAds();
  const staleKept = p.state.live.snapshot.ble.advertisements.length;
  // Another screen: the update as it is.
  p.state.view = "overview"; p._visitView = "overview"; p.state._viewVisit = 2;
  const other = snapOf(); p.state.live.snapshot = other; p._mergeHeldAds();
  const otherSame = p.state.live.snapshot === other && other.ble.advertisements.length === 2;
  // Back on Bluetooth: a new visit asks again.
  p.state.view = "bluetooth"; p._visitView = "bluetooth"; p.state._viewVisit = 3;
  p.state.live.snapshot = snapOf(); p._mergeHeldAds(); await flush();
  const callsThree = calls.length;
  // A failed answer at the next visit: none shown, not the last visit's.
  answer = () => new Error("down");
  p.state._viewVisit = 4;
  p.state.live.snapshot = snapOf(); p._mergeHeldAds(); await flush();
  p.state.live.snapshot = snapOf(); p._mergeHeldAds();
  const afterFail = p.state.live.snapshot.ble.advertisements.length;
  const pCalls = calls.length;
  // Below the count (no held_ads): untouched.
  const small = { ble: { radios: [], advertisements: [ad("C4:00:00:00:00:01", "s1", 5)] } };
  p.state.live.snapshot = small; p._mergeHeldAds();
  const smallSame = p.state.live.snapshot === small && !small.ble._heldMerged;

  // On the log's word: an advert leaving the update is kept when the log says it is held
  // now, not otherwise; one the log says left goes; a missed part of the log shows none.
  answer = () => answerOf(HELD_ADS);
  const w = panel();
  const two = [ad("C4:00:00:00:00:01", "s1", 5), ad("C4:00:00:00:00:02", "s1", 2000)];
  w.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf() } };
  w._mergeHeldAds(); await flush();
  w.state.live.snapshot = snapOf({ held_ads: 2 }, [...two, ad("E1:00:00:00:00:01", "s1", 890), ad("E1:00:00:00:00:02", "s1", 890)]);
  w._mergeHeldAds();
  now += 20000;
  w.state.live.snapshot = snapOf({ held_ads: 4, held_log: ALOG(4, [["E1:00:00:00:00:01|s1", 1]]) }, two, 7000);
  w._mergeHeldAds();
  const onWord = shown(w);
  w.state.live.snapshot = snapOf({ held_ads: 3, held_log: ALOG(5, [["E1:00:00:00:00:01|s1", 1], ["C4:5A:00:00:00:0A|s2", 0]]) }, two, 7000);
  w._mergeHeldAds();
  const leftOut = shown(w);
  const asked = calls.length;
  w.state.live.snapshot = snapOf({ held_ads: 3, held_log: ALOG(12, [["x|s1", 0]]) }, two);
  w._mergeHeldAds();
  const missed = { shown: shown(w), asked: calls.length - asked };
  out.adWord = { onWord, leftOut, missed };

  // Kept on the log's word, then a new visit within 30 s whose answer has it too: once.
  // (bcprobe ads_dup)
  const twice = panel(() => answerOf([ad("H1", "s1", 4000), ad("H2", "s1", 5000)]));
  const snap2 = (ads, held, oldest, log) => ({ ble: { radios: [], advertisements: ads, held_ads: held, held_at: srv(),
    held_since_ts: srv() - oldest, held_log: log } });
  twice.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snap2([ad("L1", "s1", 5)], 2, 5000, ALOG(3)) } };
  twice._mergeHeldAds(); await flush();
  now += 5000; twice.state.live.snapshot = snap2([ad("L1", "s1", 5), ad("X", "s1", 890)], 2, 5005, ALOG(3)); twice._mergeHeldAds();
  now += 5000; twice.state.live.snapshot = snap2([ad("L1", "s1", 5)], 3, 5010, ALOG(4, [["X|s1", 1]])); twice._mergeHeldAds();
  const afterCross = shown(twice);
  twice.state.view = "monitor"; twice._visitView = "monitor"; twice.state._viewVisit = 2;
  twice._callWS = async () => wire(answerOf([ad("X", "s1", 900), ad("H1", "s1", 4005), ad("H2", "s1", 5005)], 4));
  now += 5000; twice.state.live.snapshot = snap2([ad("L1", "s1", 5)], 3, 5015, ALOG(4, [["X|s1", 1]])); twice._mergeHeldAds();
  await flush();
  const afterAnswer = shown(twice);
  now += 5000; twice.state.live.snapshot = snap2([ad("L1", "s1", 5)], 3, 5020, ALOG(4, [["X|s1", 1]])); twice._mergeHeldAds();
  out.adTwice = { afterCross, afterAnswer, nextUpdate: shown(twice) };

  // Held, heard again (in the update), held again: once, the newest copy, the other held
  // one never pushed out. (bcprobe ads_dup2)
  const back = panel(() => answerOf([ad("X", "s1", 3000), ad("H", "s1", 5000)]));
  let oldest = 5000, seq = 3;
  const step = (ads, held, events = []) => {
    now += 5000; oldest += 5; seq += events.length;
    back.state.live.snapshot = snap2(ads, held, oldest, ALOG(seq, events)); back._mergeHeldAds();
    return back.state.live.snapshot.ble.advertisements.map(a => a.address + ":" + Math.round(a.age_s));
  };
  back.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snap2([ad("L", "s1", 5)], 2, oldest, ALOG(3)) } };
  back._mergeHeldAds(); await flush();
  const b1 = step([ad("L", "s1", 5)], 2);
  const b2 = step([ad("L", "s1", 5), ad("X", "s1", 2)], 1);           // X heard again
  const b3 = step([ad("L", "s1", 5), ad("X", "s1", 895)], 1);         // about 15 minutes on (abridged)
  const b4 = step([ad("L", "s1", 5)], 2, [["X|s1", 1]]);               // X held again
  const b5 = step([ad("L", "s1", 5)], 2);
  out.adBack = { b1, b2, b3, b4, b5 };

  // Held now and no copy here (it never came through the band): asked again, at most every 30 s.
  let asks = 0;
  const unseen = panel(() => { asks++; return answerOf(HELD_ADS); });
  unseen.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf() } };
  unseen._mergeHeldAds(); await flush();
  now += 5000; unseen.state.live.snapshot = snapOf({ held_ads: 3, held_log: ALOG(4, [["Z9|s1", 1]]) }); unseen._mergeHeldAds(); await flush();
  const asksSoon = asks;
  now += 5000; unseen.state.live.snapshot = snapOf({ held_ads: 3, held_log: ALOG(5, [["Z9|s1", 1], ["Z8|s1", 1]]) }); unseen._mergeHeldAds(); await flush();
  const asksAgainSoon = asks;
  now += 31000; unseen.state.live.snapshot = snapOf({ held_ads: 3, held_log: ALOG(6, [["Z7|s1", 1]]) }); unseen._mergeHeldAds(); await flush();
  out.adUnseen = { asksSoon, asksAgainSoon, asksLater: asks };

  // No update for two minutes (a page in the background, a phone asleep): what is here stays.
  // A page nobody can see asks for nothing; once seen it asks at once, and the answer replaces
  // the list: what was kept from before the pause goes unless the answer has it.
  {
    let asks = 0, ans = () => answerOf([ad("H1", "s1", 4000), ad("H2", "s1", 5000)]);
    const q = panel(() => { asks++; return ans(); });
    q.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snap2([ad("L1", "s1", 5)], 2, 9000, ALOG(3)) } };
    q._mergeHeldAds(); await flush();
    now += 5000; q.state.live.snapshot = snap2([ad("L1", "s1", 5), ad("X", "s1", 890)], 2, 9000, ALOG(3)); q._mergeHeldAds();
    now += 5000; q.state.live.snapshot = snap2([ad("L1", "s1", 5)], 3, 9000, ALOG(4, [["X|s1", 1]])); q._mergeHeldAds();
    const kept = shown(q);
    // Two minutes on, the page hidden: X and H2 left meanwhile (long gone from the log), Z became held.
    now += 120000;
    document.visibilityState = "hidden";
    q.state.live.snapshot = snap2([ad("L1", "s1", 5)], 10, 9000, ALOG(40, [["Z|s1", 1]])); q._mergeHeldAds();
    await flush();
    const hidden = { shown: shown(q), asks };
    now += 5000;
    q.state.live.snapshot = snap2([ad("L1", "s1", 5)], 10, 9000, ALOG(41, [["Z|s1", 1], ["Y|s1", 1]])); q._mergeHeldAds();
    await flush();
    const stillHidden = asks;
    // Seen again: asked at once; the list is the old one until the answer is in.
    document.visibilityState = "visible";
    ans = () => answerOf([ad("Y", "s1", 905), ad("Z", "s1", 910), ad("H1", "s1", 4135)], 41);
    now += 5000;
    q.state.live.snapshot = snap2([ad("L1", "s1", 5)], 10, 9000, ALOG(41, [["Z|s1", 1], ["Y|s1", 1]])); q._mergeHeldAds();
    const asking = { shown: shown(q), asks };
    await flush();
    const answered = shown(q);
    for (let i = 0; i < 6; i++) {
      now += 5000; q.state.live.snapshot = snap2([ad("L1", "s1", 5)], 10, 9000, ALOG(41, [["Z|s1", 1], ["Y|s1", 1]])); q._mergeHeldAds();
    }
    await flush();
    out.adPause = { kept, hidden, stillHidden, asking, answered, later: shown(q), asks };
    delete document.visibilityState;
  }
  // The adverts' answer slower than the log's 30 s, ten minutes on Bluetooth: asked again 30 s
  // after each answer comes in, not the moment it does.
  {
    let seq = 3, asks = 0;
    const waiting = [];
    const q = panel();
    q._callWS = () => {
      asks++;
      const at = seq;
      return new Promise((res) => waiting.push({ due: now + 40000, res: () => res(wire(answerOf(HELD_ADS, at))) }));
    };
    q.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf({ held_log: ALOG(seq) }) } };
    q._mergeHeldAds();
    for (let i = 0; i < 120; i++) {
      now += 5000; seq += 1;
      q.state.live.snapshot = snapOf({ held_log: ALOG(seq, [["Q" + seq + "|s1", 0]]) });
      q._mergeHeldAds();
      for (const w of waiting.splice(0)) { if (w.due <= now) w.res(); else waiting.push(w); }
      await flush();
    }
    out.adSlow = { asks };
  }

  // No log (nothing held at the server then): not an answer.
  const z = panel(() => ({ advertisements: [], log: null }));
  z.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf() } };
  z._mergeHeldAds(); await flush();
  out.adNoLog = { list: z._heldAds.list, failed: z._heldAds.failedAt > 0 };

  // A day of updates every 5 s on a street: an advert leaving for the held ones each update
  // (the log names it), the server holding 200 of them; every hour one of them heard again
  // and held again; a second visit's answer each hour too: never more than 200 on the screen
  // or kept, each advert once, in order.
  const d = panel(() => answerOf([], 0));
  d.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf({ held_ads: 1, held_log: ALOG(0) }) } };
  d._mergeHeldAds(); await flush();
  let maxShown = 0, maxKept = 0, maxArray = 0, ordered = true, once = true, dCalls = 1;
  const recentAds = [];
  let dseq = 0;
  for (let i = 0; i < 17280; i++) {
    now += 5000;
    const ads = [ad("C4:00:00:00:00:01", "s1", 5), ad("D6:" + i, "s1", 890)];
    if (i) { recentAds.push(["D6:" + (i - 1) + "|s1", 1]); dseq++; }
    if (i % 720 === 360) ads.push(ad("D6:" + (i - 100), "s1", 3));            // one held, heard again
    if (i % 720 === 361) { recentAds.push(["D6:" + (i - 101) + "|s1", 1]); dseq++; }   // and held again
    while (recentAds.length > 6) recentAds.shift();
    d.state.live.snapshot = snapOf({ held_ads: 200, held_log: ALOG(dseq, recentAds.slice()) }, ads, 200 * 5 + 900);
    if (i % 720 === 700) {                                                         // a second visit
      d.state._viewVisit++;
      const held = [];
      for (let k = i - 1; k > i - 150; k--) held.push(ad("D6:" + k, "s1", 900 + (i - 1 - k) * 5));
      d._callWS = async (m) => { dCalls++; return wire(answerOf(held, dseq)); };
    }
    d._mergeHeldAds();
    if (i % 720 === 700) { await flush(); }
    const list = d.state.live.snapshot.ble.advertisements;
    maxShown = Math.max(maxShown, list.length);
    maxKept = Math.max(maxKept, d._heldAds.where.size + d._heldAds.watch.size);
    maxArray = Math.max(maxArray, d._heldAds.crossed.length);
    const keys = list.map(a => a.address + "|" + a.source);
    if (new Set(keys).size !== keys.length) once = false;
    if (i % 97 === 0) for (let j = 1; j < list.length; j++) if (list[j].age_s < list[j - 1].age_s) ordered = false;
  }
  out.adverts = {
    before, renders, order: merged.map(a => a.address + "|" + a.source),
    ages: merged.map(a => Math.round(a.age_s)), polls, lastAges: last.slice(2).map(a => Math.round(a.age_s)),
    cut, staleKept, otherSame, callsThree, afterFail, calls: pCalls, smallSame,
    day: { maxShown, maxKept, ordered, once, calls: dCalls, arrayBounded: maxArray < 2 * 1024 + 400 },
    status: { s2: scannerStatus({ source: "s2", held_ads: true }, []).label, s3: scannerStatus({ source: "s3" }, []).label },
    heard: [...SD.heardSources({ ble: { radios: [{ source: "s2", held_ads: true }, { source: "s3" }], advertisements: [ad("x", "s1", 1)] } })].sort(),
  };
}

// ── The panel as it runs (#91, the review's A1): the update comes every 5 s through _getLiveSnapshot,
// and only the Overview and Pure Live are drawn with each one; Devices is drawn when it opens and on a
// click. Then a pause: no update for two minutes. ──
{
  const hex = (i) => ("0" + i.toString(16).toUpperCase()).slice(-2);
  const band = (i) => ({ key: "ble:C4:77:00:00:00:" + hex(i), address: "C4:77:00:00:00:" + hex(i), kind: "ble",
    name: "C4:77:00:00:00:" + hex(i), age_s: 850, held_ts: 3e9 + i });
  const heldRow = (o, age_s) => ({ ...o, age_s, away: true, room: "" });
  const upd = (list, log) => ({ objects: { list, summary: { total: list.length + 300, identified: 1, unidentified: list.length - 1 + 300,
    ble: list.length + 300, entities: 0, held_old: 300, held_shown: 300, held_since_ts: 1e9, held_log: log } },
    ble: { radios: [], advertisements: [], diag: { ok: true, errors: [] } } });
  const dev = makeCtx(objModel(2), { view: "devices", _devicesTab: "all", _viewVisit: 1 });
  const p = new Panel();
  p.state = dev.ctx.state;
  p._visitView = "devices";
  let current = upd([LIVE, MINE], LOG(5));
  p._callWS = async (m) => m.type === "padspan_ha/live_snapshot" ? { snapshot: JSON.parse(JSON.stringify(current)) } : {};
  p._recomputeDerived = () => {}; p._logEvent = () => {}; p._scheduleRender = () => {};
  await p._getLiveSnapshot();
  DEV.render(dev.ctx); await flush();                       // opened: asked once
  const opened = text(DEV.render(dev.ctx));
  // Two minutes of updates, the screen not drawn: each a stranger about to be held, the one before it logged as held.
  let seq = 5;
  const recent = [];
  for (let i = 0; i < 24; i++) {
    now += 5000;
    if (i) { seq++; recent.push([band(i - 1).key, 1]); while (recent.length > 6) recent.shift(); }
    current = upd([LIVE, MINE, band(i)], LOG(seq, recent.slice()));
    await p._getLiveSnapshot();
  }
  // A click, two minutes after the last drawing.
  const click = text(DEV.render(dev.ctx));
  out.polled = { opened: opened.includes(OLD_A.address) && opened.includes(OLD_B.address),
    a: click.includes(OLD_A.address), b: click.includes(OLD_B.address),
    first: click.includes(band(0).address), last: click.includes(band(22).address), now: click.includes(band(23).address),
    calls: heldCalls(dev.log) };

  // No update for two minutes. Meanwhile OLD_B and band 0 left the held ones (long gone from the log), band 23
  // became held; in the last 30 s band 1 left and NEW became held.
  const NEW = { key: "ble:C4:88:00:00:00:01", address: "C4:88:00:00:00:01", kind: "ble", name: "C4:88:00:00:00:01", held_ts: 3e9 + 50 };
  now += 120000;
  seq += 40;
  current = upd([LIVE, MINE], LOG(seq, [[NEW.key, 1], [band(1).key, 0]]));
  await p._getLiveSnapshot();
  const h = dev.ctx.state._heldObjects;
  const missed = { missed: h.missed, calls: heldCalls(dev.log) };
  const answer2 = [heldRow(NEW, 900), heldRow(band(23), 1000)];
  for (let i = 22; i >= 2; i--) answer2.push(heldRow(band(i), 1000 + 5 * (23 - i)));
  answer2.push(OLD_A);
  dev.ctx.actions.wsCall = async (type) => { dev.log.calls.push(type); return { list: JSON.parse(JSON.stringify(answer2)), log: { epoch: "e1", seq }, built_s_ago: 0 }; };
  // The click: the list as it was (never blank), asked again at once, drawn again with the answer.
  const r0 = dev.log.renders;
  const asking = text(DEV.render(dev.ctx));
  await flush();
  const redrawn = dev.log.renders - r0;
  const fresh = text(DEV.render(dev.ctx));
  // The next updates: nothing more asked.
  for (let i = 0; i < 12; i++) { now += 5000; seq++; current = upd([LIVE, MINE], LOG(seq, [[NEW.key, 1]])); await p._getLiveSnapshot(); }
  DEV.render(dev.ctx); await flush();
  out.paused = { ...missed,
    asking: { a: asking.includes(OLD_A.address), b: asking.includes(OLD_B.address), first: asking.includes(band(0).address),
      leftLately: asking.includes(band(1).address), calls: heldCalls(dev.log) },
    redrawn,
    fresh: { a: fresh.includes(OLD_A.address), b: fresh.includes(OLD_B.address), first: fresh.includes(band(0).address),
      second: fresh.includes(band(2).address), became: fresh.includes(band(23).address), new: fresh.includes(NEW.address) },
    callsLater: heldCalls(dev.log), kept: h.kept.size };
}

// ── Presence names a held device's advert from the advert; Monitor's Room Occupancy counts the held ones ──
{
  const PRES = await V("presence.js");
  const ads = [
    { address: "C4:5A:00:00:00:0C", source: "s1", rssi: -60, age_s: 1000, name: "", best_name: "Apple device",
      _xref: { key: "ble:C4:5A:00:00:00:0C", kind: "ble", label: "C4:5A:00:00:00:0C" } },          // held: its device isn't listed
    { address: "C4:5A:00:00:00:0D", source: "s1", rssi: -61, age_s: 1000, name: "",
      _xref: { key: "ble:C4:5A:00:00:00:0D", kind: "ble", label: "Galaxy Buds" } },                 // held, no name of its own
    { address: "C4:5A:00:00:00:0E", source: "s1", rssi: -62, age_s: 30, name: "", best_name: "Apple device", _xref: null },
  ];
  const rows = (model) => {
    const c = makeCtx(model, { view: "presence", roomTagMap: {} });
    c.ctx.state.live.snapshot.ble = { radios: [{ source: "s1", name: "Office" }], advertisements: ads };
    return text(PRES.render(c.ctx));
  };
  const held = rows(objModel(2)), small = rows(objModel(0));
  out.presence = {
    named: held.includes("Apple device \u00b7 00:00:0C"), label: held.includes("Galaxy Buds"),
    noDevice: held.includes("C4:5A:00:00:00:0E") && !held.includes("00:00:0E\u00b7") && !held.includes("Apple device \u00b7 00:00:0E"),
    belowTheCount: !small.includes("Apple device") && !small.includes("Galaxy Buds") && small.includes("C4:5A:00:00:00:0C"),
  };
  const occupancy = (model, quiet) => {
    const c = makeCtx(model, { view: "monitor", _monitorTab: "insights", settings: { quiet_mode: quiet } });
    c.ctx.state.live.snapshot.rooms_discovered = [];
    const page = MON.render(c.ctx);
    const row = all(page).find(n => n.tagName === "DIV" && (n.children || []).length === 3
      && (n.children[0]._text || n.children[0].textContent || "") === "Unknown");
    return row ? Number(row.children[2]._text || row.children[2].textContent) : 0;
  };
  out.occupancy = { held: occupancy(objModel(2), false), quiet: occupancy(objModel(2), true), small: occupancy(objModel(0), false) };
}

console.log(JSON.stringify(out));
