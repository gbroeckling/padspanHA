// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Tell a person (tell.py; the owner, 2026-12-06: "a more innovative approach
// to announcements", not whole-house paging): a person's card on the map has
// "Tell…", which opens this sheet: who it is for, the message, Send. Where it
// goes is the backend's to decide and to say: a speaker in the room they are
// in, their phone, or held until they are home. This module only composes and
// shows what came of it.
//
//   the sheet    "To": every Home Assistant person, each with where a message
//                would go now (tell_status), the one whose card it was opened
//                from picked; the message (300 characters at most, the
//                backend's own limit); Send. The answer is a toast.
//   the card     when a person's card opens, what the caller has waiting for
//                them (its text is never sent back, only that it waits) with
//                Cancel, and how their last message to them ended.
//
// Loaded by the Atlas page only while the house has Tell a person on
// (lights_panel.js _tell): off, this file is never fetched and nothing is
// asked. Mounted where every card the Atlas opens goes (dialog_keys.js showCard), in a shadow root of its own, so styled
// inline (the robot card's look, robovac_card.js). Imports its words and the
// dialogs' keyboard, nothing else. Its words are the "atlas1" group.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`).catch(() => ({ t: _fill }));
// Escape closes the sheet as ✕ does, Tab stays in it, and the focus goes back where it was (dialog_keys.js). Optional.
const KEYS = await import(`./dialog_keys.js${new URL(import.meta.url).search}`).catch(() => null);

/** A message's longest (screens.py MESSAGE_MAX, which the backend holds it to). */
export const MESSAGE_MAX = 300;
// The owner's open choice 4 (tell.py): someone who is out is reached from the "To" list alone. false: only people at
// home are listed, and nobody out can be written to.
export const TO_INCLUDES_OUT = true;

const C = {
  overlay: "position:fixed;inset:0;z-index:10000;background:rgba(3,8,5,.58);backdrop-filter:blur(6px);"
    + "-webkit-backdrop-filter:blur(6px);display:flex;justify-content:center;align-items:flex-end",
  sheet: "width:100%;max-width:520px;max-height:82vh;overflow:auto;padding:14px 16px 18px;box-sizing:border-box;"
    + "background:linear-gradient(180deg,#101f15,#0b1710);border:1px solid rgba(120,190,155,.26);"
    + "border-radius:18px 18px 0 0;color:#e2e8f0;font:13px/1.45 Inter,system-ui,sans-serif;box-shadow:0 -12px 50px rgba(0,0,0,.6)",
  head: "display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:8px",
  title: "font-weight:800;font-size:16px;color:#5eead4",
  muted: "font-size:12px;color:#94a3b8",
  row: "display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0",
  btn: "font-size:12px;font-weight:600;padding:6px 14px;border-radius:8px;cursor:pointer;min-height:34px;"
    + "background:rgba(255,255,255,.03);border:1px solid rgba(120,190,155,.18);color:rgba(226,240,232,.85)",
  primary: "font-size:12px;font-weight:600;padding:6px 14px;border-radius:8px;cursor:pointer;min-height:34px;"
    + "color:#e2e8f0;background:#2d6a4f;border:1px solid #52b788",
  input: "font:13px/1.45 Inter,system-ui,sans-serif;padding:6px 8px;border-radius:6px;border:1px solid rgba(120,190,155,.25);"
    + "background:#0a140e;color:#e2e8f0;box-sizing:border-box;width:100%",
  close: "all:unset;cursor:pointer;padding:0 4px;font-size:18px;line-height:1;color:rgba(226,240,232,.7)",
};
const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
const clock = (s) => new Date(s * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** Where a message for this person would go now, in words (tell_status's {home, room, speak, phone}). */
export function whereWords(p){
  if (!p || p.home !== true) return t("out: waits until home");
  if (p.speak && p.room) return t("{room} · speaker", { room: p.room });
  if (p.phone) return t("phone");
  return t("no speaker or phone");
}

/** What came of a message (tell_send's {state, room, until}), for the toast: [words, bad news]. */
export function sentWords(r, name){
  const s = r && r.state;
  if (s === "spoken") return [r.room ? t("Said to {name} in {room}", { name, room: r.room }) : t("Said to {name}", { name }), false];
  if (s === "phone") return [t("Sent to {name}'s phone", { name }), false];
  if (s === "held") return [t("{name} is out: it waits until they are home, until {time} at the latest", { name, time: clock(r.until) }), false];
  if (s === "waiting") return [t("{name} is on the move: it is said where they stop, or sent to their phone", { name }), false];
  if (s === "no_route") return [t("{name} is near no speaker that can speak, and has no phone in Home Assistant", { name }), true];
  return [t("The message did not reach {name}", { name }), true];
}

const ENDED = {
  spoken: () => t("said on a speaker"), phone: () => t("sent to their phone"), expired: () => t("not delivered in 12 hours"),
  cancelled: () => t("cancelled"), no_route: () => t("not delivered"), failed: () => t("not delivered"),
};

let _open = null;
export function closeTell(){
  if (!_open) return;
  const o = _open;
  _open = null;
  if (o.stopHear) o.stopHear();
  try { o.overlay.remove(); } catch (_) { /* gone with the page */ }
  if (o.release) o.release();
}
/** The sheet as it is now, for the tests: {to: [[person, words]], picked, text, sending} or null. */
export function tellState(){
  return _open ? { to: _open.people.map(p => [p.id, _open.label(p)]), picked: _open.to.value, text: _open.box.value, sending: _open.sending } : null;
}

/** The sheet's frame, the same for a person and a room: the overlay, the title with ✕, the message box, Send and Cancel. */
function _frame(title){
  closeTell();
  const overlay = mk("div", C.overlay), sheet = mk("div", C.sheet);
  if (typeof window !== "undefined" && window.innerWidth > 768) { overlay.style.alignItems = "center"; sheet.style.borderRadius = "16px"; }
  sheet.className = "ps-tell";
  sheet.setAttribute("role", "dialog");
  sheet.setAttribute("aria-label", title);
  overlay.appendChild(sheet);
  if (!KEYS) overlay.addEventListener("click", (e) => { if (e.target === overlay) closeTell(); });
  for (const ev of ["pointerdown", "pointerup", "wheel"]) sheet.addEventListener(ev, (e) => e.stopPropagation());
  // The ✕ every card the Atlas opens has (dialog_keys.js closeButton).
  let x;
  if (KEYS) x = KEYS.closeButton(closeTell);
  else {
    x = mk("button", C.close, "✕");
    x.type = "button"; x.title = t("Close");
    x.addEventListener("click", (e) => { e.stopPropagation(); closeTell(); });
  }
  const head = mk("div", C.head);
  head.append(mk("div", C.title, title), x);
  const box = mk("textarea", C.input + ";min-height:72px;resize:vertical");
  box.maxLength = MESSAGE_MAX;
  box.placeholder = t("Your message");
  box.setAttribute("aria-label", t("Your message"));
  const left = mk("span", C.muted, `0 / ${MESSAGE_MAX}`);
  const send = mk("button", C.primary, t("Send")), cancel = mk("button", C.btn, t("Cancel"));
  send.type = "button"; cancel.type = "button";
  const foot = mk("div", C.row);
  foot.append(send, cancel, left);
  cancel.addEventListener("click", (e) => { e.stopPropagation(); closeTell(); });
  return { overlay, sheet, head, box, left, send, foot };
}
/** Puts the sheet on the page as every card the Atlas opens (dialog_keys.js showCard): inside the page that opened it
 *  (a wall's scale, turn and full screen), a tap outside or Escape closes it, the focus goes back. */
function _mount(o, sheet, box){
  if (KEYS) o.release = KEYS.showCard(sheet, { overlay: o.overlay, close: closeTell, focus: box });
  else (document.body || document.documentElement).appendChild(o.overlay);
}

/**
 * The sheet. api: the host's {ws(msg) → Promise (its own wrapper, so a refusal is said as everywhere), toast(words,
 * bad), errorText(error)}; eid: the person whose card it was opened from.
 */
export function openTell(api, eid){
  const { overlay, sheet, head, box, left, send, foot } = _frame(t("Tell a person"));
  const to = mk("select", C.input);
  to.setAttribute("aria-label", t("To"));
  const toRow = mk("div", C.row);
  toRow.append(mk("span", C.muted, t("To")), to);
  sheet.append(head, toRow, box,
    mk("div", C.muted, t("Said on a speaker in the room they are in; with none that can speak without stopping the music, sent to their phone; out, kept until they are home.")),
    foot);

  const o = { overlay, to, box, people: [], sending: false, release: null,
    label: (p) => `${p.name} (${whereWords(p)})` };
  _open = o;
  const ready = () => { send.disabled = o.sending || !o.to.value || !box.value.trim(); send.style.opacity = send.disabled ? "0.45" : ""; };
  const fill = () => {
    while (to.firstChild) to.removeChild(to.firstChild);
    for (const p of o.people) { const op = mk("option", null, o.label(p)); op.value = p.id; to.appendChild(op); }
    to.value = o.people.some(p => p.id === eid) ? eid : (o.people[0] ? o.people[0].id : "");
    ready();
  };
  box.addEventListener("input", () => { left.textContent = `${box.value.length} / ${MESSAGE_MAX}`; ready(); });
  to.addEventListener("change", ready);
  send.addEventListener("click", async (e) => {
    e.stopPropagation();
    if (send.disabled) return;
    const p = o.people.find(q => q.id === to.value);
    o.sending = true; ready();
    try {
      const r = await api.ws({ type: "padspan_ha/tell_send", person: to.value, message: box.value.trim() });
      if (_open === o) closeTell();
      api.toast(...sentWords(r, p ? p.name : to.value));
    } catch (err) {
      o.sending = false; ready();
      api.toast(api.errorText(err), true);
    }
  });
  fill();
  _mount(o, sheet, box);
  // Who can be written to, and where it would go now: asked once, as the sheet opens.
  Promise.resolve().then(() => api.ws({ type: "padspan_ha/tell_status" })).then((s) => {
    if (_open !== o) return;
    o.people = ((s && s.people) || []).filter(p => p && p.id && (TO_INCLUDES_OUT || p.home === true));
    fill();
  }, (err) => { if (_open === o) { closeTell(); api.toast(api.errorText(err), true); } });
  return sheet;
}

/** What came of an announcement (tell_room's {state, room}), for the toast: [words, bad news]. */
export function announcedWords(r, room){
  return r && r.state === "spoken" ? [t("Said in {room}", { room }), false] : [t("Nothing was said in {room}", { room }), true];
}

// The room buttons and the mic button, big enough for a finger on a wall.
const BIG = ";font-size:15px;min-height:48px;padding:8px 18px";
// The room picked last on this screen, picked again when the sheet opens from the rail (kept in the browser only).
const ROOM_KEY = "padspan_announce_room";
const lastRoom = () => { try { return globalThis.localStorage.getItem(ROOM_KEY) || ""; } catch (_) { return ""; } };
const keepRoom = (r) => { try { globalThis.localStorage.setItem(ROOM_KEY, r); } catch (_) { /* not kept: picked again next time */ } };

/**
 * Announce in a room: the message is said on what can speak in that room now, whoever is there (tell_room). From a
 * room's sheet ("Announce…"; the owner, 2026-12-06: "Add it. The room feature") the room is that one. From the rail's
 * 📢 (room null; the owner, 2026-12-07, after taps on a room's floor kept switching its lights: "think of something
 * better") the rooms that can speak now are buttons (tell_status's rooms), the one picked last on this screen picked
 * again. With a microphone the page may use, 🎤 Speak puts what was said into the box (hear), to be read before Send.
 */
export function openAnnounce(api, room){
  const fixed = typeof room === "string" && room.trim() ? room : null;
  const { overlay, sheet, head, box, left, send, foot } = _frame(fixed ? t("Announce in {room}", { room: fixed }) : t("Announce in a room"));
  const title = head.firstChild, picks = mk("div", C.row), note = mk("div", C.muted), btns = [];
  sheet.append(head, ...(fixed ? [] : [picks]), box, note, foot);
  const o = { overlay, to: { value: fixed || "" }, box, people: [], rooms: [], sending: false, release: null, stopHear: null, label: () => o.to.value };
  _open = o;
  const ready = () => { send.disabled = o.sending || !o.to.value || !box.value.trim(); send.style.opacity = send.disabled ? "0.45" : ""; };
  const paint = () => {
    for (const b of btns) { const on = b._room === o.to.value; b.style.cssText = (on ? C.primary : C.btn) + BIG; b.setAttribute("aria-pressed", on ? "true" : "false"); }
    title.textContent = o.to.value ? t("Announce in {room}", { room: o.to.value }) : t("Announce in a room");
    note.textContent = o.to.value ? t("Said on a speaker in {room} that can speak without stopping the music, whoever is there.", { room: o.to.value })
      : !fixed && o.asked && !o.rooms.length ? t("Nothing in any room can speak now without stopping the music.") : "";
    ready();
  };
  const typed = () => { left.textContent = `${box.value.length} / ${MESSAGE_MAX}`; ready(); };
  box.addEventListener("input", typed);
  send.addEventListener("click", async (e) => {
    e.stopPropagation();
    if (send.disabled) return;
    if (typeof api.ctl === "function") api.ctl("announce_send");   // the Atlas page's count of its controls (sent or not)
    const where = o.to.value;
    o.sending = true; ready();
    try {
      const r = await api.ws({ type: "padspan_ha/tell_room", room: where, message: box.value.trim() });
      if (!fixed) keepRoom(where);
      if (_open === o) closeTell();
      api.toast(...announcedWords(r, where));
    } catch (err) {
      o.sending = false; ready();
      api.toast(api.errorText(err), true);
    }
  });
  const hass = typeof api.hass === "function" ? api.hass() : null;
  if (canHear(hass)) {
    const mic = mk("button", C.btn + BIG, `🎤 ${t("Speak")}`);
    mic.type = "button";
    let h = null;
    const idle = () => { h = null; o.stopHear = null; mic.disabled = false; mic.style.cssText = C.btn + BIG; mic.textContent = `🎤 ${t("Speak")}`; };
    mic.addEventListener("click", (e) => {
      e.stopPropagation();
      if (h) { h.stop(); return; }                                  // Stop: what was said so far is heard
      mic.style.cssText = C.primary + BIG + ";background:#7f1d1d;border-color:#f87171";
      mic.textContent = `■ ${t("Stop")}`;
      h = hear(hass, {
        onState: (st) => { if (_open === o && st === "hearing") { mic.disabled = true; mic.textContent = t("Hearing…"); } },
        onText: (words) => {
          if (_open !== o) return;
          idle();
          if (!words) { api.toast(t("Nothing was heard"), true); return; }
          box.value = `${box.value.trim() ? `${box.value.trim()} ` : ""}${words}`.slice(0, MESSAGE_MAX);
          typed();
        },
        onError: (why) => { if (_open !== o) return; idle(); api.toast(why ? t("Could not hear: {why}", { why }) : t("Could not hear"), true); },
      });
      o.stopHear = () => { if (h) h.cancel(); };
    });
    foot.insertBefore(mic, send);
  }
  paint();
  _mount(o, sheet, box);
  if (!fixed) {
    // The rooms that can speak now: asked once, as the sheet opens; tell_room checks again when it is sent.
    Promise.resolve().then(() => api.ws({ type: "padspan_ha/tell_status" })).then((s) => {
      if (_open !== o) return;
      o.asked = true;
      o.rooms = ((s && s.rooms) || []).filter(r => typeof r === "string" && r);
      for (const r of o.rooms) {
        const b = mk("button", C.btn + BIG, r);
        b.type = "button"; b._room = r;
        b.addEventListener("click", (e) => { e.stopPropagation(); o.to.value = r; paint(); });
        btns.push(b); picks.appendChild(b);
      }
      const last = lastRoom();
      o.to.value = o.rooms.includes(last) ? last : o.rooms.length === 1 ? o.rooms[0] : "";
      paint();
    }, (err) => { if (_open === o) { closeTell(); api.toast(api.errorText(err), true); } });
  }
  return sheet;
}

// ── Speak instead of typing (the owner, 2026-12-07: "That computer has a mic, why is that not a part of this??") ────
// The mic's sound, 16 kHz 16-bit mono, goes to Home Assistant's own speech-to-text, its preferred Assist pipeline's,
// asked as Home Assistant's own Assist dialog asks it: assist_pipeline/run with the stt stage alone, the sound as binary
// messages led by the run's handler number, one with the number alone to end it. Its silence detection ends a
// sentence; else Stop, or HEAR_MAX_MS. What it heard goes into the box; nothing is sent by hearing.
export const HEAR_MAX_MS = 15000;
export const HEAR_RATE = 16000;
const WORKLET = "registerProcessor('ps-hear',class extends AudioWorkletProcessor{process(i){const c=i[0]&&i[0][0];"
  + "if(c&&c.length){const o=new Int16Array(c.length);for(let k=0;k<c.length;k++){const s=Math.max(-1,Math.min(1,c[k]));"
  + "o[k]=s<0?s*32768:s*32767;}this.port.postMessage(o,[o.buffer]);}return true;}});";

/** Whether this screen can hear: a microphone the page may use (https, or an address the browser treats as safe), the
 *  audio worklet, and Home Assistant's connection to stream it on. */
export function canHear(hass){
  const w = globalThis, nav = w.navigator;
  return !!(hass && hass.connection && typeof hass.connection.subscribeMessage === "function" && hass.connection.socket
    && nav && nav.mediaDevices && typeof nav.mediaDevices.getUserMedia === "function"
    && (w.AudioContext || w.webkitAudioContext) && typeof w.AudioWorkletNode === "function" && w.isSecureContext !== false);
}

/** Listens once. cb: onState("hearing") once the speaking is over, then onText(words, "" for nothing) or onError(why).
 *  Returns {stop: end listening, what was said is still heard; cancel: drop it all, nothing is told}. */
export function hear(hass, cb){
  const w = globalThis, sock = hass.connection.socket, early = [];
  let ended = false, micOn = false, stopped = false, endSent = false, handler = null, unsub = null, ctx = null, stream = null, timer = null;
  const chunk = (pcm) => {
    if (handler === null) { early.push(pcm); return; }
    const d = new Uint8Array(1 + pcm.byteLength);
    d[0] = handler;
    d.set(new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength), 1);
    try { sock.send(d); } catch (_) { /* the connection went: the run's own error says so */ }
  };
  const micOff = () => {
    micOn = false;
    if (timer) { clearTimeout(timer); timer = null; }
    if (stream) { for (const tr of stream.getTracks()) tr.stop(); stream = null; }
    if (ctx) { Promise.resolve(ctx.close()).catch(() => {}); ctx = null; }
  };
  // The mic off and the end told (once the run's number is known): what was sent is heard.
  const endAudio = () => {
    stopped = true;
    micOff();
    if (handler !== null && !endSent) { endSent = true; try { sock.send(new Uint8Array([handler])); } catch (_) { /* gone */ } }
  };
  const finish = (fn) => {
    if (ended) return;
    ended = true;
    micOff();
    if (unsub) { const u = unsub; unsub = null; Promise.resolve().then(u).catch(() => {}); }
    if (fn) fn();
  };
  const onEvent = (ev) => {
    if (!ev || ended) return;
    const d = ev.data || {};
    if (ev.type === "run-start") {
      const id = d.runner_data && d.runner_data.stt_binary_handler_id;
      if (typeof id !== "number") { finish(() => cb.onError("")); return; }
      handler = id;
      for (const p of early.splice(0)) chunk(p);
      if (!micOn) endAudio();                                       // stopped before the run started
    } else if (ev.type === "stt-vad-end") {
      endAudio(); cb.onState("hearing");
    } else if (ev.type === "stt-end") {
      finish(() => cb.onText(String((d.stt_output && d.stt_output.text) || "").trim()));
    } else if (ev.type === "error") {
      finish(() => (d.code === "stt-no-text-recognized" ? cb.onText("") : cb.onError(String(d.message || d.code || ""))));
    } else if (ev.type === "run-end") {
      finish(() => cb.onText(""));
    }
  };
  (async () => {
    try {
      stream = await w.navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      if (ended || stopped) { micOff(); finish(() => cb.onText("")); return; }
      ctx = new (w.AudioContext || w.webkitAudioContext)({ sampleRate: HEAR_RATE });
      const url = w.URL.createObjectURL(new w.Blob([WORKLET], { type: "text/javascript" }));
      try { await ctx.audioWorklet.addModule(url); } finally { w.URL.revokeObjectURL(url); }
      if (ended || stopped) { micOff(); finish(() => cb.onText("")); return; }
      const node = new w.AudioWorkletNode(ctx, "ps-hear");
      node.port.onmessage = (e) => { if (micOn) chunk(e.data); };
      ctx.createMediaStreamSource(stream).connect(node);
      micOn = true;
      timer = setTimeout(() => { endAudio(); if (!ended) cb.onState("hearing"); }, HEAR_MAX_MS);
      // The run starts once the mic is on, so a slow "Allow" never runs its time out.
      unsub = await hass.connection.subscribeMessage(onEvent, { type: "assist_pipeline/run", start_stage: "stt", end_stage: "stt",
        input: { sample_rate: HEAR_RATE } }, { resubscribe: false });
      if (ended && unsub) { const u = unsub; unsub = null; Promise.resolve().then(u).catch(() => {}); }
    } catch (err) {
      const name = err && err.name;
      finish(() => cb.onError(name === "NotAllowedError" || name === "SecurityError" ? t("The microphone is not allowed on this screen")
        : String((err && (err.message || err.code)) || err || "")));
    }
  })();
  return { stop: () => { if (!ended) { endAudio(); cb.onState("hearing"); } }, cancel: () => finish(null) };
}

/**
 * A person's card just opened (el, on either map): what the caller has waiting for them, each with Cancel, and how
 * their last message to them ended. One read; a card closed meanwhile, or a read that fails, gets nothing.
 */
export async function cardWaiting(api, eid, el){
  let s = null;
  try { s = await api.ws({ type: "padspan_ha/tell_status" }); } catch (_) { return; }
  if (!s || s.enabled !== true || !el || el.isConnected === false) return;
  const line = "display:flex;gap:8px;align-items:center;margin-top:6px;font-size:12px;color:#fbbf24";
  const mine = (s.waiting || []).filter(m => m && m.to === eid);
  for (const m of mine) {
    const row = mk("div", line), b = mk("button", C.btn + ";min-height:0;padding:3px 10px", t("Cancel"));
    row.setAttribute("data-tell-waiting", m.id);
    b.type = "button";
    b.addEventListener("click", async (e) => {
      e.stopPropagation();
      b.disabled = true;
      try {
        await api.ws({ type: "padspan_ha/tell_cancel", message_id: m.id });
        row.remove();
        api.toast(t("Message cancelled"));
      } catch (err) { b.disabled = false; api.toast(api.errorText(err), true); }
    });
    row.append(mk("span", "flex:1", m.why === "out" ? t("Your message waits until they are home (until {time})", { time: clock(m.until) })
      : t("Your message waits for them to stop moving")), b);
    el.appendChild(row);
  }
  const last = s.last && Object.prototype.hasOwnProperty.call(s.last, eid) ? s.last[eid] : null;
  if (!mine.length && last && ENDED[last.state]) {
    const d = mk("div", C.muted + ";margin-top:6px", t("Your last message: {how} ({time})", { how: ENDED[last.state](), time: clock(last.at) }));
    d.setAttribute("data-tell-last", last.state);
    el.appendChild(d);
  }
}
