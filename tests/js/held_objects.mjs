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
// with its age grown and its merges laid over the listed devices, a stranger
// kept when it leaves the update, a failed answer, and the slider let go past
// 15 minutes and back. Prints one JSON line for tests/test_big_crowd_panel.py.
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
const objModel = (held) => ({ list: [LIVE, MINE], summary: { total: 2 + held, identified: 1, unidentified: 1 + held, ble: 2 + held, entities: 0,
  ...(held ? { held_old: held, held_shown: held, held_since_ts: 1e9 } : {}) } });

let now = 1_000_000;
Date.now = () => now;

const ANSWER = { list: [LIVE_AGAIN, OLD_B, OLD_A], absorbed: [],          // newest held_ts first, as the server sorts
  merged: { [LIVE.key]: { was: { all_addresses: undefined, _dedup_reason: undefined },
                          now: { all_addresses: [LIVE.address, "C4:5A:00:00:00:0C"], _dedup_reason: "same_manuf_data" } } } };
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
    loaded, calls: heldCalls(hi.log), keys: merged.list.map(o => o.key),
    ages: merged.list.map(o => o.age_s), liveFolded: merged.list[0].all_addresses, liveReason: merged.list[0]._dedup_reason,
    liveUntouched: m.list[0] === LIVE && !LIVE.all_addresses && m.list.length === 2, summarySame: merged.summary === m.summary,
  };
  // The 5 s update, again and again, ten minutes on: nothing more asked.
  for (let i = 0; i < 120; i++) { now += 5000; HELD.withHeld(hi.ctx, m, () => { loaded++; }); }
  await flush();
  const sameOpening = heldCalls(hi.log);
  // The next opening of the screen asks again.
  hi.ctx.state._viewVisit = 2;
  HELD.withHeld(hi.ctx, m, () => { loaded++; });
  await flush();
  out.openings = { sameOpening, nextOpening: heldCalls(hi.log), loaded };

  // A stranger about to be held (held_ts) is kept once it leaves; one with no
  // held_ts (the server lets it go: a throwaway address) isn't.
  const leaving = { key: "ble:C4:5A:00:00:00:0D", address: "C4:5A:00:00:00:0D", kind: "ble", name: "x", age_s: 880, held_ts: 2e9 };
  const throwaway = { key: "ble:12:5A:00:00:00:0E", address: "12:5A:00:00:00:0E", kind: "ble", name: "y", age_s: 880 };
  HELD.withHeld(hi.ctx, { list: [LIVE, MINE, leaving, throwaway], summary: { ...m.summary, held_shown: 3 } });
  now += 60000;
  const kept = HELD.withHeld(hi.ctx, { list: m.list, summary: { ...m.summary, held_shown: 3 } });
  const k = kept.list.find(o => o.key === leaving.key);
  // The server lets it go (older than held_since_ts): it goes from the screen too.
  const gone = HELD.withHeld(hi.ctx, { list: m.list, summary: { ...m.summary, held_shown: 3, held_since_ts: 2e9 + 1 } });
  out.leaving = { kept: !!k, age: k && Math.round(k.age_s), once: kept.list.filter(o => o.key === leaving.key).length,
    throwaway: kept.list.some(o => o.key === throwaway.key), goneAfter: !gone.list.some(o => o.key === leaving.key),
    answerGone: !gone.list.some(o => o.key === OLD_A.key) };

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

  // The answer's merge laid over a listed device the update changed since: its newer values win,
  // what the merge added stays. A listed device a held row took is not shown with them.
  const ov = HELD.overlay({ key: "k", all_addresses: ["B1", "B2"], name: "New name", manufacturer_data: { "6": "x", "7": "y" } },
    { was: { all_addresses: ["B1"], name: "Old", manufacturer_data: { "6": "x" }, _dedup_reason: undefined },
      now: { all_addresses: ["A9", "B1"], name: "Unknown BLE (2 rotations)", manufacturer_data: { "6": "x", "117": "z" }, _dedup_reason: "same_manuf_data" } });
  const ab = makeCtx(m, { objAgeMax: 3600 }, { list: [OLD_A], merged: {}, absorbed: [LIVE.key] });
  HELD.withHeld(ab.ctx, m); await flush();
  const abList = HELD.withHeld(ab.ctx, m).list.map(o => o.key);
  out.overlay = { addrs: ov.all_addresses, name: ov.name, md: ov.manufacturer_data, reason: ov._dedup_reason,
    absorbedHidden: !abList.includes(LIVE.key) && abList.includes(OLD_A.key) };

  // A day of updates every 5 s on a street: a stranger leaving for the held ones each update (and
  // a throwaway one the server lets go), the server holding 300 and letting the oldest go
  // (held_since_ts): never more than that on the screen or kept.
  const day = makeCtx(m, { objAgeMax: 3600 }, { list: [], merged: {}, absorbed: [] });
  HELD.withHeld(day.ctx, m); await flush();
  let maxShown = 0, maxKept = 0, lastShown = 0;
  const t0 = now;
  for (let i = 0; i < 17280; i++) {
    now += 5000;
    const ts = 2e9 + i * 5;                                // its row's time (server seconds)
    const band = { key: "ble:C4:77:" + i, address: "x" + i, kind: "ble", age_s: 850, held_ts: ts };
    const nrpa = { key: "ble:12:77:" + i, address: "y" + i, kind: "ble", age_s: 850 };
    const sm = { ...m.summary, held_shown: 300, held_since_ts: ts - 300 * 5 };
    const shown = HELD.withHeld(day.ctx, { list: [LIVE, MINE, band, nrpa], summary: sm });
    lastShown = shown.list.length;
    maxShown = Math.max(maxShown, lastShown);
    maxKept = Math.max(maxKept, day.ctx.state._heldObjects.leaving.size);
  }
  out.day = { maxShown, lastShown, maxKept, hours: Math.round((now - t0) / 3600000), calls: heldCalls(day.log) };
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
{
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
  const Panel = new Function("HELD_AD_VIEWS", "HELD_AD_LEAVING_S", `return class { ${lift("\n  _mergeHeldAds(){")} };`)(eval(views), leavingS);
  const scannerStatus = new Function("t", `${lift("function scannerStatus(radio, ads){")}; return scannerStatus;`)((s) => s);
  const SD = await V("status_dot.js");
  const ad = (address, source, age_s) => ({ address, source, age_s, rssi: -70 });
  const HELD_ADS = [ad("C4:00:00:00:00:01", "s1", 5), ad("C4:5A:00:00:00:0A", "s2", 4000), ad("C4:5A:00:00:00:0B", "s1", 7000)];
  let calls = [], renders = 0, answer = { advertisements: HELD_ADS };
  const p = new Panel();
  p._callWS = async (m) => { calls.push(m.type); if (answer instanceof Error) throw answer; return answer; };
  p._scheduleRender = () => { renders++; };
  const snapOf = (extra = {}, ads = null) => ({ ble: { radios: [{ source: "s1" }, { source: "s2", held_ads: true }],
    advertisements: ads || [ad("C4:00:00:00:00:01", "s1", 5), ad("C4:00:00:00:00:02", "s1", 2000)], held_ads: 2, held_oldest_s: 7000, ...extra } });
  p.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf() } };
  p._visitView = "bluetooth";
  p._mergeHeldAds();
  const before = p.state.live.snapshot.ble.advertisements.length;
  await flush();
  const merged = p.state.live.snapshot.ble.advertisements;
  // Updates every 5 s for ten minutes: none asks again; each gets the held ones back.
  let polls = 0;
  for (let i = 0; i < 120; i++) { now += 5000; p.state.live.snapshot = snapOf({ held_oldest_s: 7000 + (i + 1) * 5 }); p._mergeHeldAds(); polls += p.state.live.snapshot.ble.advertisements.length === 4 ? 1 : 0; }
  const last = p.state.live.snapshot.ble.advertisements;
  // The server lets the oldest go (held_oldest_s below it, one held): it goes from the screen.
  p.state.live.snapshot = snapOf({ held_oldest_s: 4700, held_ads: 1 }); p._mergeHeldAds();
  const cut = p.state.live.snapshot.ble.advertisements.map(a => a.address + "|" + a.source);
  // Another screen: the update as it is.
  p.state.view = "overview"; p._visitView = "overview"; p.state._viewVisit = 2;
  const other = snapOf(); p.state.live.snapshot = other; p._mergeHeldAds();
  const otherSame = p.state.live.snapshot === other && other.ble.advertisements.length === 2;
  // Back on Bluetooth: a new visit asks again.
  p.state.view = "bluetooth"; p._visitView = "bluetooth"; p.state._viewVisit = 3;
  p.state.live.snapshot = snapOf(); p._mergeHeldAds(); await flush();
  const callsThree = calls.length;
  // A failed answer at the next visit: none shown, not the last visit's.
  answer = new Error("down");
  p.state._viewVisit = 4;
  p.state.live.snapshot = snapOf(); p._mergeHeldAds(); await flush();
  p.state.live.snapshot = snapOf(); p._mergeHeldAds();
  const afterFail = p.state.live.snapshot.ble.advertisements.length;
  // Below the count (no held_ads): untouched.
  const small = { ble: { radios: [], advertisements: [ad("C4:00:00:00:00:01", "s1", 5)] } };
  p.state.live.snapshot = small; p._mergeHeldAds();
  const smallSame = p.state.live.snapshot === small && !small.ble._heldMerged;
  // A day of updates every 5 s on a street: an advert leaving for the held ones each update, the
  // server holding 200 of them: never more than that on the screen or kept, the list in order.
  answer = { advertisements: [] };
  const d = new Panel();
  d._callWS = async () => answer;
  d._scheduleRender = () => {};
  d.state = { dataMode: "live", view: "bluetooth", _viewVisit: 1, live: { snapshot: snapOf({ held_ads: 1 }) } };
  d._visitView = "bluetooth";
  d._mergeHeldAds(); await flush();
  let maxShown = 0, maxKept = 0, ordered = true;
  for (let i = 0; i < 17280; i++) {
    now += 5000;
    const ads = [ad("C4:00:00:00:00:01", "s1", 5), ad("D6:" + i, "s1", 890)];
    d.state.live.snapshot = snapOf({ held_ads: 200, held_oldest_s: 200 * 5 + 900 }, ads);
    d._mergeHeldAds();
    const list = d.state.live.snapshot.ble.advertisements;
    maxShown = Math.max(maxShown, list.length);
    maxKept = Math.max(maxKept, d._heldAds.crossed.length + d._heldAds.list.length + d._heldAds.watch.size);
    if (i % 997 === 0) for (let j = 1; j < list.length; j++) if (list[j].age_s < list[j - 1].age_s) ordered = false;
  }
  out.adverts = {
    before, renders, order: merged.map(a => a.address + "|" + a.source),
    ages: merged.map(a => Math.round(a.age_s)), polls, lastAges: last.slice(2).map(a => Math.round(a.age_s)),
    cut, otherSame, callsThree, afterFail, calls: calls.length, smallSame,
    day: { maxShown, maxKept, ordered },
    status: { s2: scannerStatus({ source: "s2", held_ads: true }, []).label, s3: scannerStatus({ source: "s3" }, []).label },
    heard: [...SD.heardSources({ ble: { radios: [{ source: "s2", held_ads: true }, { source: "s3" }], advertisements: [ad("x", "s1", 1)] } })].sort(),
  };
}
console.log(JSON.stringify(out));
