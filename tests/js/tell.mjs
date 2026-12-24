// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Tell a person in the panel (views/tell.js, the two person cards), run under
// the DOM shim with every module load recorded:
//
//   table   whose thing is whose, on the one table
//           (tests/fixtures/person_place_cases.json): the map's rule
//           (live_aboard_tracked.js peopleOf over trackedOf), printed for the
//           Python side to hold equal to tell.person_place; and, where a case
//           says who is home, the map's own answer for someone Home Assistant
//           calls unknown (wantedOf draws them in their room only while home)
//   off     with Tell a person off (no host handed in), a person's card on
//           the flat map is exactly what it was: the same lines, no button,
//           nothing read as it opens; tell.js is never fetched
//   card    on, the flat map's card has "Tell…" (Live Aboard's button row):
//           a press closes the card and opens the sheet for that person; as
//           the card opens it is told so once, and what waits is drawn into
//           it with Cancel (never a message's text)
//   sheet   "To" lists every person with where a message would go now, the
//           tapped one picked; Send asks tell_send once and toasts what came
//           of it; a refusal keeps the sheet and says why; nothing is sent
//           while it is empty
//
// usage: tell.mjs <www/padspan-ha dir> <person_place_cases.json>
// prints one JSON line: { cases: {name: result}, failures: [...], table: [...], home: [...] }

import * as nodeModule from "node:module";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2], TABLE = process.argv[3];
if (!WWW || !TABLE) { console.error("usage: tell.mjs <www/padspan-ha dir> <person_place_cases.json>"); process.exit(2); }
const loaded = [];
if (typeof nodeModule.registerHooks !== "function") {
  console.log(JSON.stringify({ cases: {}, failures: [{ name: "harness", detail: `node ${process.version} has no module.registerHooks` }], table: [] }));
  process.exit(1);
}
nodeModule.registerHooks({ load(url, context, nextLoad) { loaded.push(url); return nextLoad(url, context); } });
install(globalThis);
const winL = {};
globalThis.addEventListener = (t, f) => { (winL[t] ||= new Set()).add(f); };
globalThis.removeEventListener = (t, f) => { if (winL[t]) winL[t].delete(f); };

const url = (p) => pathToFileURL(join(WWW, p)).href;
const tellLoaded = () => loaded.some(u => /\/views\/tell\.js/.test(u));
const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tryCase = async (name, fn) => { try { await fn(); } catch (e) { failures.push({ name, detail: String(e && e.stack || e).slice(0, 900) }); cases[name] = false; } };
const settle = async () => { for (let i = 0; i < 8; i++) await new Promise(r => globalThis._realSetTimeout(r, 0)); };
const SECRET = "the spare key is under the blue pot";

// ── the one table ───────────────────────────────────────────────────────────
const TR = await import(url("views/live_aboard_tracked.js"));
const T = JSON.parse(readFileSync(TABLE, "utf8"));
const table = T.cases.map(c => Object.fromEntries(
  TR.peopleOf(c.states, TR.trackedOf({ objects: { list: c.objects } }), c.carries).map(P => [P.eid, P.at ? P.at.key : null])));
await tryCase("table: every case as the table says", async () => {
  const bad = T.cases.filter((c, i) => JSON.stringify(table[i]) !== JSON.stringify(c.theirs)).map(c => c.why);
  check("table: every case as the table says", !bad.length && T.cases.length >= 15, bad);
});

// ── the flat map's card ─────────────────────────────────────────────────────
const AB = await import(url("views/atlas_aboard.js"));
const ISO = await import(url("views/iso_lights.js"));
const NS = "http://www.w3.org/2000/svg";
const rect = (floor_id, x0, y0, x1, y1) => ({ type: "poly", floor_id, points_m: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]] });
const MODEL = { floors: [{ id: "main", name: "Main", elevation_m: 0 }], room_geometry_m: { Kitchen: rect("main", 0, 0, 4, 4), Den: rect("main", 5, 0, 9, 4) } };
const STATES = {
  "person.alice": { state: "home", attributes: { friendly_name: "Alice", device_trackers: ["device_tracker.alice_phone"] }, last_changed: new Date(Date.now() - 3600e3).toISOString() },
  "person.bob": { state: "not_home", attributes: { friendly_name: "Bob" }, last_changed: new Date(Date.now() - 3600e3).toISOString() },
};
const SNAP = { objects: { list: [
  { key: "phone:alice", kind: "ble", name: "Alice's phone", linked_entities: ["device_tracker.alice_phone"], x_m: 3, y_m: 3, floor_id: "main", room: "Kitchen", age_s: 2 },
] } };
function layer(name, over = {}) {
  const L = AB.liveLayer(name), svg = document.createElementNS(NS, "svg");
  L.draw({ stage: { querySelector: () => svg }, frame: ISO.fabricFrame(MODEL, MODEL.floors, 150, 0), frameKey: "150|0", model: MODEL, states: STATES, file: null,
           people: true, tags: true, hideNames: false, focused: () => true, outdoor: ISO.isOutdoorFloorId, home: () => document.body, ...over }, SNAP);
  const tap = () => { const g = svg._all().find(n => n.getAttribute && n.getAttribute("data-live-key") === "person.alice");
    for (const f of g._listeners.click || []) f({ type: "click", stopPropagation() {} }); };
  return { L, tap, alice: () => L.state().find(i => i.key === "person.alice") };
}
const cardEl = () => document.body._all().find(n => String(n.className || "").split(" ").includes("lv-live-card")) || null;
const shape = (n) => [n.localName, n.textContent, n.children.map(shape)];

// Who is home, for the cases that say: each of the case's rooms on a map, and the people wantedOf draws there.
const home = T.cases.map(c => {
  if (!c.home) return null;
  const rooms = [...new Set(c.objects.map(o => o.room).filter(Boolean))];
  const model = { floors: MODEL.floors, room_geometry_m: Object.fromEntries(rooms.map((r, i) => [r, rect("main", 5 * i, 0, 5 * i + 4, 4)])) };
  const drawn = TR.wantedOf({ model, snapshot: { objects: { list: c.objects } }, states: c.states, carries: c.carries, people: true, tags: false })
    .filter(w => w.kind === "person").map(w => w.key);
  return Object.fromEntries(Object.keys(c.home).map(eid => [eid, drawn.includes(eid)]));
});
await tryCase("table: someone unknown is home as the table says", async () => {
  const bad = T.cases.filter((c, i) => JSON.stringify(home[i]) !== JSON.stringify(c.home || null)).map(c => c.why);
  check("table: someone unknown is home as the table says", !bad.length && home.filter(Boolean).length >= 3, bad);
});

let offShape = null;
await tryCase("off: a person's card on the flat map is what it was: no button, nothing read as it opens, tell.js never fetched", async () => {
  const a = layer("t-off");
  const card = a.alice().card;
  a.tap();
  const el = cardEl();
  offShape = JSON.stringify(shape(el));
  const tracked = TR.trackedOf(SNAP), P = TR.peopleOf(STATES, tracked, null).find(p => p.eid === "person.alice");
  check("off: a person's card on the flat map is what it was: no button, nothing read as it opens, tell.js never fetched",
    JSON.stringify(card) === JSON.stringify(TR.personCard(P, STATES["person.alice"], null)) && Object.keys(card).sort().join() === "lines,title"
    && el.children.length === 1 + card.lines.length && !el._all().some(n => n.localName === "button" && n.textContent !== "✕") && !tellLoaded(),
    { card, keys: Object.keys(card), kids: el.children.length, loaded: tellLoaded() });
  AB.closeCard(); a.L.clear();
  // An unset or empty host is off too.
  for (const tell of [null, undefined, false]) {
    const b = layer("t-off2", { tell });
    b.tap();
    check(`off: tell ${String(tell)} draws the same card`, JSON.stringify(shape(cardEl())) === offShape && !b.alice().card.buttons, b.alice().card);
    AB.closeCard(); b.L.clear();
  }
});

await tryCase("card: on, the flat map's card has Tell…; it says the card opened once, and a press closes it and opens the sheet", async () => {
  const opened = [], asked = [];
  const a = layer("t-on", { tell: { open: (eid) => opened.push(eid), card: (eid, el) => asked.push([eid, el]) } });
  const card = a.alice().card;
  a.tap();
  const el = cardEl();
  const btn = el._all().find(n => n.localName === "button" && n.textContent === "Tell…");
  const before = { asked: asked.length, opened: opened.length, sameEl: asked[0] && asked[0][1] === el, who: asked[0] && asked[0][0] };
  const withoutRow = JSON.stringify(shape({ localName: el.localName, textContent: "", children: el.children.slice(0, -1) }).slice(2));
  btn.click();
  check("card: on, the flat map's card has Tell…; it says the card opened once, and a press closes it and opens the sheet",
    card.buttons.length === 1 && card.buttons[0].text === "Tell…" && !!btn && before.asked === 1 && before.sameEl && before.who === "person.alice"
    && before.opened === 0 && opened.join() === "person.alice" && AB.cardOpen() === null
    && withoutRow === JSON.stringify(JSON.parse(offShape).slice(2)) && !tellLoaded(),
    { buttons: card.buttons, before, opened, open: AB.cardOpen() });
  a.L.clear();
});

// ── views/tell.js ───────────────────────────────────────────────────────────
const TELL = await import(url("views/tell.js"));
const PEOPLE = [
  { id: "person.alice", name: "Alice", home: true, room: "Kitchen", speak: true, phone: true },
  { id: "person.bob", name: "Bob", home: false, room: null, speak: false, phone: true },
  { id: "person.cy", name: "Cy", home: true, room: "Den", speak: false, phone: true },
  { id: "person.di", name: "Di", home: true, room: null, speak: false, phone: false },
];
function api(answers = {}) {
  const sent = [], toasts = [];
  return { sent, toasts, toast: (m, bad) => toasts.push([m, !!bad]), errorText: (e) => String(e && e.message || e),
    ws: async (m) => { sent.push(m); const a = answers[m.type]; if (a instanceof Error) throw a; return typeof a === "function" ? a(m) : a; } };
}
const STATUS = { enabled: true, people: PEOPLE, waiting: [], last: {} };
const fire = (n, type, e = {}) => { for (const f of n._listeners[type] || []) f({ type, target: n, stopPropagation() {}, preventDefault() {}, ...e }); };

await tryCase("sheet: To lists everyone with where a message would go now, the tapped one picked; Send asks once and toasts what came of it", async () => {
  const a = api({ "padspan_ha/tell_status": STATUS, "padspan_ha/tell_send": { state: "spoken", room: "Den", until: null } });
  const sheet = TELL.openTell(a, "person.cy");
  const empty = TELL.tellState();
  await settle();
  const s = TELL.tellState();
  const send = sheet._all().find(n => n.localName === "button" && n.textContent === "Send"), box = sheet._all().find(n => n.localName === "textarea");
  const greyed = send.disabled;
  fire(send, "click");                                             // nothing written yet: nothing sent
  box.value = `  ${SECRET}  `; fire(box, "input");
  const ready = !send.disabled;
  fire(send, "click"); fire(send, "click");                       // a second press while it is on its way: not sent twice
  await settle();
  const sends = a.sent.filter(m => m.type === "padspan_ha/tell_send");
  check("sheet: To lists everyone with where a message would go now, the tapped one picked; Send asks once and toasts what came of it",
    empty && empty.to.length === 0 && JSON.stringify(s.to) === JSON.stringify([["person.alice", "Alice (Kitchen · speaker)"], ["person.bob", "Bob (out: waits until home)"],
      ["person.cy", "Cy (phone)"], ["person.di", "Di (no speaker or phone)"]]) && s.picked === "person.cy" && greyed && ready
    && sends.length === 1 && JSON.stringify(sends[0]) === JSON.stringify({ type: "padspan_ha/tell_send", person: "person.cy", message: SECRET })
    && JSON.stringify(a.toasts) === JSON.stringify([["Said to Cy in Den", false]]) && TELL.tellState() === null && box.maxLength === 300,
    { empty, s, greyed, ready, sends, toasts: a.toasts, open: TELL.tellState() });
});

await tryCase("sheet: each answer in words; a refusal keeps the sheet open and says why", async () => {
  const until = Date.UTC(2026, 11, 6, 20, 0) / 1000;
  const words = Object.fromEntries(["spoken", "phone", "held", "waiting", "no_route", "failed"].map(state => [state, TELL.sentWords({ state, room: null, until }, "Bob")]));
  const a = api({ "padspan_ha/tell_status": STATUS, "padspan_ha/tell_send": Object.assign(new Error("Wait a few seconds before the next message."), { code: "too_fast" }) });
  const sheet = TELL.openTell(a, "person.bob");
  await settle();
  const box = sheet._all().find(n => n.localName === "textarea"), send = sheet._all().find(n => n.localName === "button" && n.textContent === "Send");
  box.value = "hello"; fire(box, "input"); fire(send, "click");
  await settle();
  const kept = TELL.tellState();
  fire(sheet._all().find(n => n.localName === "button" && n.textContent === "Cancel"), "click");
  check("sheet: each answer in words; a refusal keeps the sheet open and says why",
    words.spoken[0] === "Said to Bob" && !words.spoken[1] && words.phone[0] === "Sent to Bob's phone" && /^Bob is out: it waits until they are home, until .+ at the latest$/.test(words.held[0])
    && !words.held[1] && /on the move/.test(words.waiting[0]) && words.no_route[1] && words.failed[1] && words.failed[0] === "The message did not reach Bob"
    && kept && kept.picked === "person.bob" && kept.text === "hello" && !kept.sending
    && JSON.stringify(a.toasts) === JSON.stringify([["Wait a few seconds before the next message.", true]]) && TELL.tellState() === null,
    { words, kept, toasts: a.toasts });
});

await tryCase("sheet: the status that cannot be read closes it with why; a person who is out is in the list (the owner's open choice)", async () => {
  const a = api({ "padspan_ha/tell_status": new Error("Tell a person is off.") });
  TELL.openTell(a, "person.bob");
  await settle();
  check("sheet: the status that cannot be read closes it with why; a person who is out is in the list (the owner's open choice)",
    TELL.tellState() === null && JSON.stringify(a.toasts) === JSON.stringify([["Tell a person is off.", true]]) && TELL.TO_INCLUDES_OUT === true
    && TELL.whereWords({ home: false, phone: true }) === "out: waits until home" && TELL.MESSAGE_MAX === 300, a.toasts);
});

await tryCase("card: what waits for them is drawn into the opened card with Cancel, never its text; Cancel takes it back", async () => {
  const until = Date.now() / 1000 + 3600;
  const status = { enabled: true, people: PEOPLE, last: { "person.cy": { state: "spoken", at: Date.now() / 1000 - 60 } },
    waiting: [{ id: "tm_1", to: "person.bob", at: Date.now() / 1000, until, why: "out" }, { id: "tm_2", to: "person.alice", at: Date.now() / 1000, until, why: "moving" }] };
  const a = api({ "padspan_ha/tell_status": status, "padspan_ha/tell_cancel": { cancelled: true } });
  const bob = document.createElement("div"), cy = document.createElement("div"), di = document.createElement("div");
  await TELL.cardWaiting(a, "person.bob", bob);
  await TELL.cardWaiting(a, "person.cy", cy);
  await TELL.cardWaiting(a, "person.di", di);
  const row = bob.children[0], cancel = row._all().find(n => n.localName === "button");
  const words = { bob: bob.textContent, cy: cy.textContent, di: di.children.length };
  fire(cancel, "click");
  await settle();
  // Off, or a read that fails: the card stays as it was.
  const offEl = document.createElement("div"), downEl = document.createElement("div");
  await TELL.cardWaiting(api({ "padspan_ha/tell_status": { enabled: false, people: [], waiting: [], last: {} } }), "person.bob", offEl);
  await TELL.cardWaiting(api({ "padspan_ha/tell_status": new Error("down") }), "person.bob", downEl);
  check("card: what waits for them is drawn into the opened card with Cancel, never its text; Cancel takes it back",
    bob.children.length === 0 && /^Your message waits until they are home \(until .+\)Cancel$/.test(words.bob) && /^Your last message: said on a speaker \(.+\)$/.test(words.cy)
    && words.di === 0 && JSON.stringify(a.sent.filter(m => m.type === "padspan_ha/tell_cancel")) === JSON.stringify([{ type: "padspan_ha/tell_cancel", message_id: "tm_1" }])
    && JSON.stringify(a.toasts) === JSON.stringify([["Message cancelled", false]]) && offEl.children.length === 0 && downEl.children.length === 0,
    { words, sent: a.sent, toasts: a.toasts });
});

await tryCase("announce: the room's sheet asks tell_room once with the room and the message; a refusal keeps it open and says why", async () => {
  const a = api({ "padspan_ha/tell_room": { state: "spoken", room: "Kitchen" } });
  const sheet = TELL.openAnnounce(a, "Kitchen");
  const send = sheet._all().find(n => n.localName === "button" && n.textContent === "Send"), box = sheet._all().find(n => n.localName === "textarea");
  const greyed = send.disabled;
  fire(send, "click");                                             // nothing written yet: nothing sent
  box.value = `  ${SECRET}  `; fire(box, "input");
  fire(send, "click"); fire(send, "click");                       // a second press while it is on its way: not sent twice
  await settle();
  const sends = a.sent.filter(m => m.type === "padspan_ha/tell_room");
  const b = api({ "padspan_ha/tell_room": Object.assign(new Error("Nothing in that room can speak now without stopping the music."), { code: "no_speaker" }) });
  const s2 = TELL.openAnnounce(b, "Den");
  const box2 = s2._all().find(n => n.localName === "textarea");
  box2.value = "hi"; fire(box2, "input"); fire(s2._all().find(n => n.localName === "button" && n.textContent === "Send"), "click");
  await settle();
  const kept = TELL.tellState();
  fire(s2._all().find(n => n.localName === "button" && n.textContent === "Cancel"), "click");
  check("announce: the room's sheet asks tell_room once with the room and the message; a refusal keeps it open and says why",
    greyed && a.sent.length === 1 && sends.length === 1
    && JSON.stringify(sends[0]) === JSON.stringify({ type: "padspan_ha/tell_room", room: "Kitchen", message: SECRET })
    && JSON.stringify(a.toasts) === JSON.stringify([["Said in Kitchen", false]])
    && kept && kept.picked === "Den" && kept.text === "hi" && !kept.sending
    && JSON.stringify(b.toasts) === JSON.stringify([["Nothing in that room can speak now without stopping the music.", true]])
    && TELL.tellState() === null && TELL.announcedWords({ state: "failed" }, "Den")[1] === true,
    { greyed, sent: a.sent, toasts: a.toasts, kept, refused: b.toasts, open: TELL.tellState() });
});

await tryCase("announce: from the rail the rooms that can speak are buttons, none picked until one is, then the one picked last on this screen; Send asks tell_room with it", async () => {
  globalThis.localStorage.clear();
  const btn = (s, w) => s._all().find(n => n.localName === "button" && n.textContent === w);
  const text = (s, w) => s._all().some(n => n.localName === "div" && n.textContent === w);
  const a = api({ "padspan_ha/tell_status": { ...STATUS, rooms: ["Den", "Kitchen"] }, "padspan_ha/tell_room": { state: "spoken", room: "Kitchen" } });
  const sheet = TELL.openAnnounce(a, null);
  await settle();
  const rooms = sheet._all().filter(n => n.localName === "button" && n._room).map(n => n.textContent);
  const box = sheet._all().find(n => n.localName === "textarea"), send = btn(sheet, "Send");
  box.value = SECRET; fire(box, "input");
  const noRoomGreyed = send.disabled && text(sheet, "Announce in a room");
  fire(send, "click");                                             // no room picked: nothing sent
  const k = btn(sheet, "Kitchen");
  fire(k, "click");
  const picked = text(sheet, "Announce in Kitchen") && k.getAttribute("aria-pressed") === "true" && !send.disabled;
  fire(send, "click");
  await settle();
  const sends = a.sent.filter(m => m.type === "padspan_ha/tell_room");
  const b = api({ "padspan_ha/tell_status": { ...STATUS, rooms: ["Den", "Kitchen"] } });
  TELL.openAnnounce(b, null);
  await settle();
  const again = TELL.tellState();
  TELL.closeTell();
  const c = api({ "padspan_ha/tell_status": { ...STATUS, rooms: [] } });
  const none = TELL.openAnnounce(c, null);
  await settle();
  const noneSaid = text(none, "Nothing in any room can speak now without stopping the music.") && btn(none, "Send").disabled;
  TELL.closeTell();
  check("announce: from the rail the rooms that can speak are buttons, none picked until one is, then the one picked last on this screen; Send asks tell_room with it",
    JSON.stringify(rooms) === JSON.stringify(["Den", "Kitchen"]) && noRoomGreyed && picked
    && JSON.stringify(sends) === JSON.stringify([{ type: "padspan_ha/tell_room", room: "Kitchen", message: SECRET }])
    && JSON.stringify(a.toasts) === JSON.stringify([["Said in Kitchen", false]]) && TELL.tellState() === null
    && again && again.picked === "Kitchen" && noneSaid && !btn(sheet, "🎤 Speak") && TELL.canHear(null) === false,
    { rooms, noRoomGreyed, picked, sends, toasts: a.toasts, again, noneSaid });
});

await tryCase("announce: 🎤 Speak streams the mic to Home Assistant's speech-to-text (stt stage alone) and puts what it heard into the box, sending nothing", async () => {
  const sock = [], subs = [];
  let ev = null, port = null, stopped = 0, closed = 0, unsubbed = 0, deny = false;
  const hass = { connection: { socket: { send: (d) => sock.push(Array.from(d)) },
    subscribeMessage: async (cb, msg, opts) => { ev = cb; subs.push([msg, opts]); return () => { unsubbed++; }; } } };
  const nav = globalThis.navigator, saved = { md: nav.mediaDevices, AC: globalThis.AudioContext, AWN: globalThis.AudioWorkletNode };
  nav.mediaDevices = { getUserMedia: async () => { if (deny) throw Object.assign(new Error("denied"), { name: "NotAllowedError" }); return { getTracks: () => [{ stop: () => { stopped++; } }] }; } };
  globalThis.AudioContext = class { constructor(o) { this.rate = o.sampleRate; this.audioWorklet = { addModule: async () => {} }; }
    createMediaStreamSource() { return { connect: () => {} }; } close() { closed++; return Promise.resolve(); } };
  globalThis.AudioWorkletNode = class { constructor() { this.port = {}; port = this.port; } };
  try {
    const btn = (s, w) => s._all().find(n => n.localName === "button" && n.textContent === w);
    const a = Object.assign(api({ "padspan_ha/tell_status": { ...STATUS, rooms: ["Kitchen"] } }), { hass: () => hass });
    const sheet = TELL.openAnnounce(a, null);
    await settle();
    const box = sheet._all().find(n => n.localName === "textarea");
    const mic = btn(sheet, "🎤 Speak");
    fire(mic, "click");
    await settle();
    const asked = JSON.stringify(subs) === JSON.stringify([[{ type: "assist_pipeline/run", start_stage: "stt", end_stage: "stt", input: { sample_rate: 16000 } }, { resubscribe: false }]]);
    const listening = mic.textContent === "■ Stop";
    port.onmessage({ data: new Int16Array([1, -2]) });              // before the run's number: kept
    const early = sock.length;
    ev({ type: "run-start", data: { runner_data: { stt_binary_handler_id: 7 } } });
    port.onmessage({ data: new Int16Array([3]) });
    ev({ type: "stt-vad-end", data: {} });
    const hearing = mic.textContent === "Hearing…" && mic.disabled && stopped === 1;
    ev({ type: "stt-end", data: { stt_output: { text: "  dinner is ready  " } } });
    await settle();
    const heard = box.value === "dinner is ready" && mic.textContent === "🎤 Speak" && !mic.disabled && unsubbed === 1 && closed === 1;
    // Nothing recognised: said so, the box as it was.
    fire(mic, "click"); await settle();
    ev({ type: "error", data: { code: "stt-no-text-recognized", message: "No text recognized" } });
    await settle();
    // Closed while listening: the mic is let go and the run dropped.
    fire(mic, "click"); await settle();
    const st0 = stopped, un0 = unsubbed;
    TELL.closeTell();
    await settle();
    const letGo = stopped === st0 + 1 && unsubbed === un0 + 1;
    // The microphone refused on this screen.
    deny = true;
    const d = Object.assign(api({ "padspan_ha/tell_status": { ...STATUS, rooms: ["Kitchen"] } }), { hass: () => hass });
    const s2 = TELL.openAnnounce(d, null);
    await settle();
    fire(btn(s2, "🎤 Speak"), "click");
    await settle();
    TELL.closeTell();
    check("announce: 🎤 Speak streams the mic to Home Assistant's speech-to-text (stt stage alone) and puts what it heard into the box, sending nothing",
      asked && listening && early === 0 && hearing && heard && letGo
      && JSON.stringify(sock) === JSON.stringify([[7, 1, 0, 254, 255], [7, 3, 0], [7]])
      && JSON.stringify(a.toasts) === JSON.stringify([["Nothing was heard", true]])
      && JSON.stringify(d.toasts) === JSON.stringify([["Could not hear: The microphone is not allowed on this screen", true]])
      && !a.sent.some(m => m.type === "padspan_ha/tell_room"),
      { asked, listening, early, hearing, heard, letGo, sock, toasts: a.toasts, denied: d.toasts, box: box.value });
  } finally {
    nav.mediaDevices = saved.md; globalThis.AudioContext = saved.AC; globalThis.AudioWorkletNode = saved.AWN;
  }
});

console.log(JSON.stringify({ cases, failures, table, home }));
