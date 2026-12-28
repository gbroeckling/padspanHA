// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Who an alert tells, as its form shows it (views/alert_recipients.js): the places by name, the line that PadSpan
// picked them at the update, a new alert's suggestion, and what Save and the Test send. RUN: Follow (Basic and
// Advanced), Manage → Events and Settings' "Where alarms go", drawn with a fake Home Assistant.
//
// usage: follow_address.mjs <www/padspan-ha dir>; prints one JSON line.

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

install(globalThis);
const view = (name) => import(pathToFileURL(join(process.argv[2], "views", name)).href);
const FOLLOW = await view("follow.js"), MANAGE = await view("manage.js"), REC = await view("alert_recipients.js");
const wait = () => new Promise(r => globalThis._realSetTimeout(r, 10));
const el = (tag, attrs = {}, kids = []) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k === "style") n.style.cssText = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  for (const c of Array.isArray(kids) ? kids : [kids]) if (c != null) n.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
  return n;
};
const any = () => new Proxy(() => el("span"), { get: (_t, k) => (k === "then" ? undefined : any()) });
const orAny = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : any()) });

const ME = "jordan@example.com", TYPO = "jordan@exmaple.con";
const FROZEN = [["", ME], ["notify.pushover", ""]];
const SERVICES = { services: ["notify.mobile_app_pixel", "notify.pushover", "notify.smtp_home"], suggested: "notify.pushover",
  waiting: [["integration", "Google Mail"], ["changing", "notify.pixel"]], mail_targets: ["notify.smtp_home"] };
const TESTED = { ok: true, results: [{ target: "", address: ME, sent: true, code: "" },
                                     { target: "notify.pushover", address: "", sent: false, code: "unavailable" }] };

/** What a places editor shows: its lines (not its rows), the options of its first select. The alarms line with its
 *  Remove (data-alarm-share) is a box of lines: each of its own lines, the button beside it not counted as words. */
function shown(root) {
  const rec = root._all().find(n => n.getAttribute && n.getAttribute("data-recipients") !== null);
  const own = (c) => c._all().filter(x => x !== c && x.localName === "div" && !x._all().some(y => y !== x && y.localName === "div"));
  const lines = rec.children.filter(c => c.localName === "div" && !c._all().some(x => x.localName === "select"))
    .flatMap(c => (c.getAttribute("data-alarm-share") !== null ? own(c).map(x => x.textContent) : [c.textContent]));
  const sel = rec._all().find(n => n.localName === "select");
  return { rec, lines, places: lines.find(l => l.startsWith("Goes to:")) || "", options: sel.children.map(o => o.textContent) };
}

async function form(which, cfg, { refuse = null, use = false } = {}) {
  const sent = [];
  const tag = { key: "ble:x", address: "AA:00", user_label: "Keys", room: "Hall", kind: "ble" };
  const state = { dataMode: "live", complexity: which === "follow-basic" ? "basic" : "advanced", followedAddrs: new Set(), settings: {},
    model: { areas: [], floors: [] }, live: { snapshot: { objects: { list: [tag] }, ble: { radios: [], advertisements: [] } } },
    followAddr: "ble:x", manageTab: "events", _objectLabelsLoaded: true,
    followAlertConfig: which === "manage" ? { "AA:00": { ...cfg } } : { "ble:x": { ...cfg } } };
  const wsCall = async (cmd, d) => {
    sent.push([cmd, d]);
    if (cmd === "padspan_ha/notify_test") return TESTED;
    return cmd === "padspan_ha/notify_services_list" ? SERVICES : {};
  };
  const followAlertSave = async (p) => { sent.push(["save", p]); if (refuse) throw new Error(refuse); return { ok: true }; };
  const ctx = orAny({ state, toast() {}, hass: { states: {}, user: { is_admin: true } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button"), errorText: (e) => e.message }),
    actions: orAny({ wsCall, followAlertSave, renderRooms() {}, objectLabelList: async () => ({}), followAlertGet: async () => ({}) }) });
  const root = (which === "manage" ? MANAGE : FOLLOW).render(ctx);
  await wait();
  const got = shown(root);
  if (use) {
    got.rec._all().find(n => n.localName === "button" && n.textContent.startsWith("Use "))?.click();
    await wait();
  }
  const buttons = root._all().filter(n => n.localName === "button");
  buttons.find(n => n.textContent === "Save" || n.textContent === "Save Alert").click();
  await wait();
  const status = () => root._all().map(n => (n.localName === "span" ? n.textContent : "")).find(x => /^(Saved|Save failed|Pick where|Test sent|Nobody got)/.test(x)) || "";
  const afterSave = status();
  buttons.find(n => n.textContent === "Send Test" || n.textContent === "Test Notification").click();
  await wait();
  const save = sent.find(s => s[0] === "save"), test = sent.find(s => s[0] === "padspan_ha/notify_test");
  return { lines: got.lines, places: got.places, options: got.options, status: afterSave, test: status(),
           saved: save && save[1].config.recipients, used: use ? save && save[1].config.recipients : undefined,
           tested: test && test[1].recipients, testedState: test ? (test[1].places_state ?? null) : undefined,
           savedState: save ? (save[1].config._places_state ?? null) : undefined };
}

// A page whose read of the alerts was refused (not_ready while PadSpan's alerts load): followAlertConfig never set. It
// draws no form (no Save, no Test) and so can save nothing. failed: the read failing (panel.js followAlertReadError).
async function unread(which, failed = null) {
  const saves = [];
  const tag = { key: "ble:x", address: "AA:00", user_label: "Keys", room: "Hall", kind: "ble" };
  const state = { dataMode: "live", complexity: which === "follow-basic" ? "basic" : "advanced", followedAddrs: new Set(), settings: {},
    model: { areas: [], floors: [] }, live: { snapshot: { objects: { list: [tag] }, ble: { radios: [], advertisements: [] } } },
    followAddr: "ble:x", manageTab: "events", _objectLabelsLoaded: true, followAlertReadError: failed };
  const ctx = orAny({ state, toast() {}, hass: { states: {}, user: { is_admin: true } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button"), errorText: (e) => e.message }),
    actions: orAny({ wsCall: async (cmd) => (cmd === "padspan_ha/notify_services_list" ? SERVICES : {}),
                     followAlertSave: async (p) => { saves.push(p); return { ok: true }; }, renderRooms() {},
                     objectLabelList: async () => ({}), followAlertGet: async () => false }) });
  const root = (which === "manage" ? MANAGE : FOLLOW).render(ctx);
  await wait();
  const buttons = root._all().filter(n => n.localName === "button" && /^(Save|Save Alert|Send Test|Test Notification)$/.test(n.textContent));
  buttons.forEach(b => b.click());
  await wait();
  const card = root._all().find(n => n.getAttribute && n.getAttribute("data-alerts-reading") !== null);
  return { reading: !!card, failed: !!card && card.getAttribute("data-alerts-failed") !== null,
           lines: card ? card.children.slice(1).map(c => c.textContent) : [],
           buttons: buttons.map(b => b.textContent), saved: saves.length, text: root.textContent };
}

// A stored value that is not an alert (follow_alert_get answers it as it is: a damaged or hand-edited file), beside a
// good alert: the page draws, Manage lists it with Delete, drawn again too, and Delete asks to delete exactly it;
// Follow, on the device whose value it is, draws a new alert's form.
async function notAnAlert(which, value) {
  const deleted = [], saves = [];
  const tag = { key: "ble:x", address: "AA:00", user_label: "Keys", room: "Hall", kind: "ble" };
  const good = { on_arrive: true, notify_service: "notify.pushover", recipients: [["notify.pushover", ""]], recipients_of: ["notify.pushover", ""] };
  const state = { dataMode: "live", complexity: which === "follow-basic" ? "basic" : "advanced", followedAddrs: new Set(), settings: {},
    model: { areas: [], floors: [] }, live: { snapshot: { objects: { list: [tag] }, ble: { radios: [], advertisements: [] } } },
    followAddr: "ble:x", manageTab: "events", _objectLabelsLoaded: true,
    followAlertConfig: which === "manage" ? { "AA:00": good, odd: value } : { "ble:x": value } };
  let root;
  const draw = () => { root = (which === "manage" ? MANAGE : FOLLOW).render(ctx); };
  const ctx = orAny({ state, toast() {}, hass: { states: {}, user: { is_admin: true } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button"), errorText: (e) => e.message }),
    actions: orAny({ wsCall: async (cmd) => (cmd === "padspan_ha/notify_services_list" ? SERVICES : {}), renderRooms: draw,
                     followAlertSave: async (p) => { saves.push(p.config); return { ok: true }; }, followAlertDelete: async (a) => { deleted.push(a); },
                     objectLabelList: async () => ({}), followAlertGet: async () => true }) });
  const rowOf = () => root._all().find(n => n.localName === "tr" && n.children[0] && n.children[0].textContent === "odd");
  try { draw(); await wait(); draw(); await wait(); } catch (e) { return { error: String(e) }; }
  const buttons = root._all().filter(n => n.localName === "button").map(n => n.textContent);
  if (which !== "manage") {
    // A place picked and saved, as on a new alert's form.
    try {
      const sel = shown(root).rec._all().find(n => n.localName === "select");
      sel.value = "notify.pushover";
      sel.dispatchEvent({ type: "change" });
      root._all().find(n => n.localName === "button" && n.textContent === "Save").click();
      await wait();
    } catch (e) { return { error: String(e) }; }
    return { form: buttons.includes("Save"), saved: saves.map(c => c.recipients) };
  }
  const row = rowOf();
  globalThis.confirm = () => true;
  row?._all().find(n => n.localName === "button" && n.textContent === "Delete")?.click();
  await wait();
  return { listed: !!row, deleted, form: buttons.includes("Save Alert") };
}

// The form after its own Save, with no reload: drawn waiting, a row picked and saved; the server's answer (the alert as
// stored, as follow_alert_get shows it) is drawn; then the row removed and saved again. That second Save must say what
// the form showed then (rows: none, so nobody), never the state it was first drawn in.
async function resave(which) {
  const saves = [];
  const key = which === "manage" ? "AA:00" : "ble:x";
  const tag = { key: "ble:x", address: "AA:00", user_label: "Keys", room: "Hall", kind: "ble" };
  const stored = { on_arrive: true, email: ME, notify_service: "notify.pushover", recipients: [["notify.pushover", ""]],
                   recipients_of: ["notify.pushover", ME] };
  const state = { dataMode: "live", complexity: which === "follow-basic" ? "basic" : "advanced", followedAddrs: new Set(), settings: {},
    model: { areas: [], floors: [] }, live: { snapshot: { objects: { list: [tag] }, ble: { radios: [], advertisements: [] } } },
    followAddr: "ble:x", manageTab: "events", _objectLabelsLoaded: true,
    followAlertConfig: { [key]: { on_arrive: true, email: ME, _places_state: "waiting", _places_now: { alert: FROZEN, alarms: FROZEN } } } };
  let root;
  const draw = () => { root = (which === "manage" ? MANAGE : FOLLOW).render(ctx); };
  const wsCall = async (cmd) => (cmd === "padspan_ha/notify_services_list" ? SERVICES : {});
  const followAlertSave = async (p) => { saves.push(p.config); return { ok: true, addr: key, config: { ...stored } }; };
  const ctx = orAny({ state, toast() {}, hass: { states: {}, user: { is_admin: true } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button"), errorText: (e) => e.message }),
    actions: orAny({ wsCall, followAlertSave, renderRooms: draw, objectLabelList: async () => ({}), followAlertGet: async () => ({}) }) });
  const save = async () => { root._all().find(n => n.localName === "button" && (n.textContent === "Save" || n.textContent === "Save Alert")).click(); await wait(); };
  draw();
  await wait();
  const sel = shown(root).rec._all().find(n => n.localName === "select");
  sel.value = "notify.pushover";
  sel.dispatchEvent({ type: "change" });
  await save();
  const after = shown(root);
  const status = root._all().map(n => (n.localName === "span" ? n.textContent : "")).find(x => /^Saved/.test(x)) || "";
  after.rec._all().find(n => n.localName === "button" && n.textContent === "Remove").click();
  await wait();
  await save();
  return { first: saves[0] && saves[0]._places_state, after: after.lines, status,
           second: saves[1] && { state: saves[1]._places_state ?? null, recipients: saves[1].recipients } };
}

// C-m: an alert with one field of a type the form does not read it as (a hand-edited file), beside the house's rooms:
// the form and Manage's list still draw, the field shows as its default, a room can be ticked, and Save sends the
// rest of the alert as it was, without the odd field.
async function oddField(which, field, value) {
  const saves = [];
  const key = which === "manage" ? "AA:00" : "ble:x";
  const tag = { key: "ble:x", address: "AA:00", user_label: "Keys", room: "Hall", kind: "ble" };
  const good = { on_room_change: true, notify_service: "notify.pushover", recipients: [["notify.pushover", ""]],
                 recipients_of: ["notify.pushover", ""] };
  const state = { dataMode: "live", complexity: which === "follow-basic" ? "basic" : "advanced", followedAddrs: new Set(), settings: {},
    model: { areas: [{ id: "den", name: "Den" }, { id: "hall", name: "Hall" }], floors: [] },
    live: { snapshot: { objects: { list: [tag] }, ble: { radios: [], advertisements: [] } } },
    followAddr: "ble:x", manageTab: "events", _objectLabelsLoaded: true,
    followAlertConfig: { [key]: { ...good, [field]: value } } };
  let root;
  const draw = () => { root = (which === "manage" ? MANAGE : FOLLOW).render(ctx); };
  const ctx = orAny({ state, toast() {}, hass: { states: {}, user: { is_admin: true } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button"), errorText: (e) => e.message }),
    actions: orAny({ wsCall: async (cmd) => (cmd === "padspan_ha/notify_services_list" ? SERVICES : {}), renderRooms: draw,
                     followAlertSave: async (p) => { saves.push(p.config); return { ok: true }; },
                     objectLabelList: async () => ({}), followAlertGet: async () => true }) });
  try {
    draw(); await wait();
    const rooms = root._all().filter(n => n.localName === "input" && n.getAttribute("type") === "checkbox" && n.parentNode && n.parentNode.textContent === "Den");
    if (rooms[0]) { rooms[0].checked = true; rooms[0].dispatchEvent({ type: "change" }); }
    root._all().find(n => n.localName === "button" && (n.textContent === "Save" || n.textContent === "Save Alert")).click();
    await wait();
  } catch (e) { return { error: String(e) }; }
  const row = root._all().find(n => n.localName === "tr" && n.children[0] && n.children[0].textContent === "Keys");
  const sent = saves[0] || {};
  return { listed: which === "manage" ? !!row : undefined, rooms: which === "manage" && row ? row.children[3].textContent : undefined,
           rooms_sent: Array.isArray(sent.watch_rooms) ? sent.watch_rooms : null,
           kept: ["on_room_change", "notify_service", "recipients"].every(k => JSON.stringify(sent[k]) === JSON.stringify(good[k])),
           oddSent: field !== "watch_rooms" && field in sent };
}

// usage: follow_address.mjs <www dir> --lines '<alert as follow_alert_get answers it>': the lines Follow's form shows.
if (process.argv[3] === "--lines") {
  const got = await form("follow-advanced", JSON.parse(process.argv[4]));
  process.stdout.write(JSON.stringify(got.lines) + "\n", () => process.exit(0));
  await new Promise(() => {});
}

const out = {};
for (const which of ["follow-basic", "follow-advanced", "manage"]) {
  out[which] = {
    frozen: await form(which, { on_arrive: true, email: ME, recipients: FROZEN, recipients_of: ["", ME], picked_at_update: FROZEN }),
    changed: await form(which, { on_arrive: true, notify_service: "notify.pushover", email: "", recipients: [["notify.pushover", ""]],
                                 recipients_of: ["notify.pushover", ""], picked_at_update: FROZEN }),
    unused: await form(which, { on_arrive: true, notify_service: "notify.pushover", recipients: [["notify.pushover", ""]],
                                recipients_of: ["notify.pushover", ""], address_not_used: TYPO, _unused_one_address: TYPO, _unused_mailboxes: [TYPO] }),
    waiting: await form(which, { on_arrive: true, email: ME, _places_state: "waiting" }),
    // Waiting, with what the automatic pick tells now (follow_alert_get's _places_now): shown, not rows.
    waitingNow: await form(which, { on_arrive: true, email: ME, _places_state: "waiting",
                                    _places_now: { alert: FROZEN, alarms: [...FROZEN, ["notify.smtp_home", ""]] } }),
    nobody: await form(which, { on_arrive: true, email: ME, _places_state: "nobody" }),
    roomNever: await form(which, { on_arrive: true, on_room_change: true, recipients: [["notify.pushover", ""]], recipients_of: ["", ""],
                                   picked_at_update: [["notify.pushover", ""]] }),
    new: await form(which, { on_arrive: true }, { use: true }),
    // A phone chosen with an address typed beside it before the update (the owner's own alert): the phone ignores it.
    phone: await form(which, { on_arrive: true, notify_service: "notify.mobile_app_pixel", email: ME }),
    refused: await form(which, { on_arrive: true }, { refuse: "Pick where to send this alert. Nobody gets it until you do." }),
    // Saved at the update with no place of its own (nothing ticked) in a house whose mail service mails the address:
    // its address and the old pick still get the house's alarms (notice_places), exactly as the update's save writes it.
    alarmsOnly: await form(which, { email: ME, recipients: [], recipients_of: ["", ME], picked_at_update: [],
                                    notice_places: [["notify.smtp_home", ""], ["", ME]] }),
    // An address nothing could mail at the update, now on a row of the owner's: nothing says it was never told.
    unusedNamed: await form(which, { on_arrive: true, email: ME, recipients: [["", ME]], recipients_of: ["notify.smtp_home", ME],
                                     notify_service: "notify.smtp_home", address_not_used: ME, _unused_one_address: ME, _unused_mailboxes: [ME] }),
    // Two addresses typed with a comma in the old field: not one email address, so never mailed (the server says so:
    // _unused_one_address ""); with one of them on a row the line stays, as the server keeps its mark (C-o: one rule,
    // alert_recipients.told_as). One address in another case and with spaces, on a row: told, so no line.
    notOne: await form(which, { on_arrive: true, notify_service: "notify.pushover", recipients: [["notify.pushover", ""]],
                                recipients_of: ["notify.pushover", ""], address_not_used: `${ME}, alex@example.com`, _unused_one_address: "",
                                _unused_mailboxes: [ME, "alex@example.com"] }),
    notOneNamed: await form(which, { on_arrive: true, recipients: [["", ME]], recipients_of: ["", ""], address_not_used: `${ME}, alex@example.com`,
                                     _unused_one_address: "", _unused_mailboxes: [ME, "alex@example.com"] }),
    oneNamed: await form(which, { on_arrive: true, recipients: [["", ` ${ME.toUpperCase()} `]], recipients_of: ["", ""],
                                  address_not_used: ME.toUpperCase(), _unused_one_address: ME, _unused_mailboxes: [ME] }),
    resave: await resave(which),
    unread: await unread(which),
    notAnAlert: {},
  };
  for (const v of [null, "x", 3, [], ["", ME]]) out[which].notAnAlert[JSON.stringify(v)] = await notAnAlert(which, v);
  out[which].oddField = {};
  for (const [field, value] of [["watch_rooms", "Hall"], ["watch_rooms", { a: 1 }], ["watch_rooms", 3], ["notice_places", "x"],
                                ["picked_at_update", { a: 1 }], ["address_not_used", ["x"]], ["email", { a: 1 }],
                                ["_places_now", { alert: "x" }], ["_label", 3]]) {
    out[which].oddField[`${field}=${JSON.stringify(value)}`] = await oddField(which, field, value);
  }
}

// panel.js _loadAlertConfigs and _dropHouseCaches on their own (their source, on a stand-in panel with its own clock
// and timers): the read's three states (not read yet / read / failing with the server's words), one timer that does
// nothing once an answer has come, and an answer counted only for the house it was asked of.
{
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(join(process.argv[2], "panel.js"), "utf-8");
  const method = (head) => {
    const at = src.indexOf(head);
    let end = src.indexOf("{", at), depth = 0;
    for (; end < src.length; end++) { if (src[end] === "{") depth++; else if (src[end] === "}" && --depth === 0) break; }
    return src.slice(src.indexOf("(", at), end + 1);
  };
  const NOT_LOADED = "PadSpan hasn't finished loading. Try again in a minute; if this keeps happening, restart Home Assistant and look for PadSpan in its log.";
  const refused = () => Object.assign(new Error(NOT_LOADED), { code: "not_ready" });
  // As home-assistant-js-websocket rejects a call a lost connection cut off (a restart of Home Assistant): the whole
  // result message; and a number alone where no connection was made.
  const LOST = { type: "result", success: false, error: { code: 3, message: "Connection lost" } };
  const UIE = await view("ui_error.js");
  const make = () => {
    const p = { state: {}, _houseGen: 1, timers: [], clock: { now: 1_766_700_000_000 }, asked: 0, drawn: 0, answer: refused,
      _scheduleRender() { p.drawn++; }, _errorText: (e) => (e && e.message) || "Something went wrong. Try again.",
      async _callWS() { p.asked++; const a = p.answer(); if (a instanceof Error || a === LOST || typeof a === "number") throw a; return a; } };
    const clock = { now: () => p.clock.now };
    p._refusedRead = new Function("UI_ERROR", `return function${method("  _refusedRead(e){")}`)(UIE);
    p._loadAlertConfigs = new Function("setTimeout", "clearTimeout", "Date", `return async function${method("  async _loadAlertConfigs(){")}`)(
      (fn, ms) => { const tm = { fn, ms }; p.timers.push(tm); return tm; },
      (tm) => { p.timers = p.timers.filter(x => x !== tm); }, clock);
    p._dropHouseCaches = new Function(`return function${method("  _dropHouseCaches(){")}`)();
    p._readAlertsAndDraw = new Function(`return async function${method("  async _readAlertsAndDraw(){")}`)();
    p.fire = async () => { const tm = p.timers.shift(); await tm.fn(); return tm.ms; };
    return p;
  };
  const read = { x: { on_arrive: true } };
  const res = {};
  {  // not_ready at a start, then the answer: reading, read again every 5 s, then read and drawn
    const p = make();
    await p._loadAlertConfigs();
    res.start = { config: p.state.followAlertConfig ?? null, error: p.state.followAlertReadError ?? null, timers: p.timers.map(t => t.ms) };
    await p._loadAlertConfigs();                                 // a refresh refused too: still one timer
    res.start.oneTimer = p.timers.length === 1;
    p.answer = () => ({ configs: read });
    await p.fire();
    res.start.answered = p.state.followAlertConfig; res.start.drawn = p.drawn; res.start.after = p.timers.length;
    p.answer = refused;
    await p._loadAlertConfigs();                                 // a restart: refused after an answer, the answer kept
    res.start.kept = p.state.followAlertConfig === read && !p.state.followAlertReadError && p.timers.length === 0;
  }
  {  // C-b: refused, then a refresh answers within the 5 s and the owner edits: the timer reads nothing, replaces nothing
    const p = make();
    await p._loadAlertConfigs();
    p.answer = () => ({ configs: { x: { on_arrive: true } } });
    await p._loadAlertConfigs();
    p.state.followAlertConfig.x.recipients = [["notify.pixel", ""]];   // his edit, not saved
    const asked = p.asked;
    await p.fire();
    res.editing = { askedAgain: p.asked - asked, kept: p.state.followAlertConfig.x.recipients, drawn: p.drawn };
  }
  {  // C-j: not_ready that does not end is still being read (the server says when its load failed: no clock here);
     // not_loaded is failing at once, in the server's words, read again every minute, then answered
    const p = make();
    const states = [];
    await p._loadAlertConfigs();
    const t0 = p.clock.now;
    while (p.clock.now - t0 < 1800000) { p.clock.now += 5000; states.push(await p.fire()); }   // half an hour
    res.stuck = { reading: !p.state.followAlertReadError && !p.state.followAlertConfig, every5: states.every(ms => ms === 5000),
                  timers: p.timers.length, drawn: p.drawn };
    p.answer = () => Object.assign(new Error("PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look for PadSpan in its log."), { code: "not_loaded" });
    p.clock.now += 5000;
    await p.fire();
    res.stuck.failed = { error: p.state.followAlertReadError, nextIn: p.timers.map(t => t.ms), drawn: p.drawn };
    await p.fire();
    res.stuck.stillFailing = !!p.state.followAlertReadError && p.timers[0].ms === 60000 && p.drawn === 1;
    p.answer = () => ({ configs: read });
    await p.fire();
    res.stuck.healed = p.state.followAlertConfig === read && p.state.followAlertReadError === null && p.drawn === 2;
  }
  {  // any other error: failing at once, in the server's words (ui_error.js errorText, as the panel's own)
    const p = make();
    p.answer = () => Object.assign(new Error("The alerts file could not be read."), { code: "home_assistant_error" });
    await p._loadAlertConfigs();
    res.other = { error: p.state.followAlertReadError, nextIn: p.timers.map(t => t.ms) };
    p.answer = refused;                                            // Home Assistant back, loading: being read again
    await p.fire();
    res.other.thenLoading = { error: p.state.followAlertReadError, nextIn: p.timers.map(t => t.ms), drawn: p.drawn };
    const q = make();
    q.answer = () => ({});                                         // an answer with no configs in it
    await q._loadAlertConfigs();
    res.other.empty = { config: q.state.followAlertConfig ?? null, failing: !!q.state.followAlertReadError };
  }
  {  // C-i: no answer reached the page (the connection lost on the first read, or none made): not read yet, read again
     // in 5 s, however long it lasts, and read once the connection is back
    res.lost = {};
    for (const [name, lost] of [["result", LOST], ["number", 3]]) {
      const p = make();
      p.answer = () => lost;
      await p._loadAlertConfigs();
      const first = { error: p.state.followAlertReadError ?? null, nextIn: p.timers.map(t => t.ms) };
      const every = [];
      for (let i = 0; i < 80; i++) { p.clock.now += 5000; every.push(await p.fire()); }   // down for 400 s
      const still = { error: p.state.followAlertReadError ?? null, every5: every.every(ms => ms === 5000), timers: p.timers.length };
      p.answer = () => ({ configs: read });                                                  // back
      p.clock.now += 5000;
      await p.fire();
      res.lost[name] = { first, still, back: p.state.followAlertConfig === read, drawn: p.drawn };
    }
    // A failing read's minute timer, then a refresh that finds the connection lost: the timer is the short one now
    const p = make();
    p.answer = () => Object.assign(new Error("Unknown error"), { code: "unknown_error" });
    await p._loadAlertConfigs();
    const was = p.timers.map(t => t.ms);
    p.answer = () => LOST;
    await p._loadAlertConfigs();
    res.lost.shortened = { was, now: p.timers.map(t => t.ms), error: p.state.followAlertReadError ?? null };
  }
  {  // C-c: the house changes while a read is out (Sample mode -> Live): the answer was the other house's; and the
     // switch itself drops what was read, so Live forms wait for Live's own answer
    const p = make();
    let release;
    p.answer = () => new Promise((r) => { release = () => r({ configs: {} }); });
    p._callWS = async () => { p.asked++; return p.answer(); };
    const out1 = p._loadAlertConfigs();
    p._houseGen++;
    release();
    await out1;
    res.otherHouse = { config: p.state.followAlertConfig ?? null, error: p.state.followAlertReadError ?? null };
    const s = make();
    s.state = { followAlertConfig: {}, followAlertReadError: { code: "x", why: "y" }, live: {} };
    s._dropHouseCaches();
    res.dropped = { config: s.state.followAlertConfig, error: s.state.followAlertReadError };
  }
  {  // C-k: a change of house (_newHouse, then _dropHouseCaches as _syncSampleHass does) draws the views again from
     // what is known of the new house, with nothing read (the alerts' Reading card), and reads its alerts, also when
     // no refresh follows and when the change cut a read off; a form's change answered after it is not taken.
    const withHouse = (p) => {
      p.$content = {};
      p.drawnWith = [];
      p._scheduleRender = () => { p.drawn++; p.drawnWith.push(p.state.followAlertConfig ?? null); };
      p._newHouse = new Function(`return function${method("  _newHouse(){")}`)();
      p._alertsChange = new Function(`return async function${method("  async _alertsChange(payload){")}`)();
      const del = src.slice(src.indexOf("followAlertDelete: async (addr)=>{") + "followAlertDelete: ".length);
      let end = del.indexOf("{"), depth = 0;
      for (; end < del.length; end++) { if (del[end] === "{") depth++; else if (del[end] === "}" && --depth === 0) break; }
      p.followAlertDelete = new Function(`return function(){ return ${del.slice(0, end + 1)}; }`)().call(p);
      return p;
    };
    const tick = () => new Promise(r => globalThis._realSetTimeout(r, 0));
    const house = {};
    {  // another tab's choice, found by the poll: no refresh follows
      const p = withHouse(make());
      p.state = { followAlertConfig: { x: { on_arrive: true } }, followAlertReadError: null, live: {} };
      p.answer = () => ({ configs: read });
      p._newHouse(); p._dropHouseCaches();
      const at = { asked: p.asked, config: p.state.followAlertConfig ?? null };
      await tick(); await tick();
      house.noRefresh = { atChange: at, drawnWith: p.drawnWith, asked: p.asked, config: p.state.followAlertConfig === read,
                          lastDrawn: p.drawnWith[p.drawnWith.length - 1] === read };
    }
    {  // a read out when the house changes: its answer is not taken, and the new house is asked
      const p = withHouse(make());
      let release;
      p._callWS = async () => { p.asked++; return p.asked === 1 ? new Promise((r) => { release = () => r({ configs: { old: {} } }); }) : { configs: read }; };
      const out1 = p._loadAlertConfigs();
      p._newHouse(); p._dropHouseCaches();
      await tick();
      release();
      await out1;
      await tick();
      house.cutOff = { asked: p.asked, config: p.state.followAlertConfig === read, timers: p.timers.length };
    }
    {  // a Delete (and a Save) whose answer comes after a change of house: done on the server, not taken into the new
       // house's read, and no error for a change that was made
      const p = withHouse(make());
      p.state = { followAlertConfig: { x: { on_arrive: true } }, followAlertReadError: null, live: {} };
      let release;
      p._callWS = async (m) => (m.type === "padspan_ha/follow_alert_get" ? { configs: { x: { on_arrive: true }, y: {} } }
        : new Promise((r) => { release = () => r({ ok: true, addr: "x", deleted: true, config: { on_arrive: false } }); }));
      const del = p.followAlertDelete("x");
      p._newHouse(); p._dropHouseCaches();
      await tick();
      release();
      let threw = null;
      try { await del; } catch (e) { threw = String(e); }
      const save = p._alertsChange({ type: "padspan_ha/follow_alert_save" });
      p._newHouse();
      release();
      house.change = { threw, kept: Object.keys(p.state.followAlertConfig || {}), saveAnswer: await save,
                       savedAs: REC.savedAs(p.state, "x", await save) };
      const q = withHouse(make());
      q.state = { followAlertConfig: { x: {} } };
      q._callWS = async () => ({ ok: true, deleted: true });
      await q.followAlertDelete("x");
      house.sameHouse = Object.keys(q.state.followAlertConfig);
    }
    res.house = house;
  }
  out.panelRead = res;
}
// The card while the read fails: the server's words and what to do (its not_loaded words say it themselves).
for (const which of ["follow-basic", "follow-advanced", "manage"]) {
  out[which].failing = {
    notLoaded: await unread(which, { code: "not_loaded", why: "PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look for PadSpan in its log.", restart: true }),
    other: await unread(which, { code: "unknown_error", why: "Unknown error" }),
  };
}

// Settings' "Where alarms go" (views/alert_recipients.js noticePlaces, under the alarm notification's switch): drawn
// from what came with the settings, asking nothing; it asks only when the person presses Change, Save or Remove.
async function settings(notices, { admin = true } = {}) {
  const saves = [], asked = [];
  const ctx = { state: {}, isAdmin: admin, ws: async (m) => { asked.push(m.type); return { ...SERVICES, notices }; }, errorText: (e) => e.message };
  const lines = (box) => box._all().filter(n => n.localName === "div" && !n._all().some(x => x.localName === "div" || x.localName === "select"))
    .map(n => n.textContent).filter(Boolean);
  const draw = () => REC.noticePlaces(el, ctx, { _notices: notices }, async (patch) => { saves.push(patch); return {}; });
  let box = draw();
  await wait();
  box = draw();                                         // drawn again, as Settings is at each refresh
  await wait();
  const drawn = lines(box), askedOnDraw = asked.length;
  const click = async (word) => { box._all().find(n => n.localName === "button" && n.textContent === word)?.click(); await wait(); };
  await click("Remove");
  await click("Change");
  const editing = lines(box);
  await click("Save");
  return { lines: drawn, askedOnDraw, editing, saved: saves };
}
out.settings = {
  picked: await settings({ follow: [], fallback: [["notify.pushover", ""]], added: [] }),
  follow: await settings({ follow: [["notify.mobile_app_pixel", ""], ["", ME]], fallback: [["notify.pushover", ""]], added: [["notify.smtp_home", ""]],
                           labels: { "notify.mobile_app_pixel": "Pixel 7" } }),
  none: await settings({ follow: [], fallback: [], added: [] }),
  waiting: await settings({ follow: [], fallback: null, added: [], waiting: [["integration", "Google Mail"], ["mailbox", "notify.home_jordan"]] }),
  member: await settings({ follow: [["notify.mobile_app_pixel", ""]], fallback: [], added: [] }, { admin: false }),
};
// What a house waits for, as anyone but an administrator gets it (ws_notify: the word, never the name).
out.waitWords = { member: REC.waitWords([["integration", ""], ["mailbox", ""]], "alert"),
                  admin: REC.waitWords([["integration", "Google Mail"]], "alert") };
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
