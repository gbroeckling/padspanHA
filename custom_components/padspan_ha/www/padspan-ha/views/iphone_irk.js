// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html

// The iPhone setup path (GitHub #69). "BLE Transmitter" is a sensor in the
// Android Companion App only; an iPhone owner looking for it finds nothing.
// An iPhone is followed by its IRK, added through HA's Private BLE Device
// integration. The phone wizard's iPhone path is behind Settings → Features →
// Experimental Features → "iPhone Setup Path" (iphone_irk_guide, off by
// default). An iPhone's row on the Overview is not (2026-12-13): it never
// gets the Android steps, and its Setup opens Add a phone.
//
// Add a phone (renderAddPhone, 2026-12-29) offers the ways of getting the key
// that work for this house now: its irk-capture key reader (the server
// prepares and watches the board: ws_key_reader.py key_reader_arm with
// board_id), the owner's Mac (Keychain Access, pasted: irk_offer_text), or
// making a key reader (KEY_READER_PAGE). Either way the key comes back as an
// offer, saved by its offer_id (irk_offer_save), so the key itself never
// comes to this page.
//
// It also holds the Android phone's one check that is not about a key
// (transmitterAdvice): the Overview's phone rows warn when the Companion
// app's BLE Transmitter is set too weak to be heard.
//
// Every text is a function (or a getter) so it is read when drawn, in the
// panel's language then (views/i18n.js; English is the key).
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`);
// Basic's focused views: an iPhone row's Setup opens just the key reader's steps.
const FOCUS = await import(`./focus.js${new URL(import.meta.url).search}`);

/** Consent (the owner, 2026-11-26): said wherever a phone is added for tracking. */
export const phoneConsent = () => t("Only add the phones of people who've agreed.");

export function iphoneGuideOn(settings) {
  return !!settings && settings.iphone_irk_guide === true;
}

/** An Apple phone or tablet, from what companion_discover / the HA device
 *  registry say about it. A name alone counts only when it says iPhone/iPad. */
export function isApplePhone(phone) {
  const p = phone || {};
  // A Mac running the Companion app is no phone: its row stays as it always was.
  if (/^\s*(mac|imac)/i.test(p.model || "") || /^\s*mac\s?os/i.test(p.os_name || "")) return false;
  if (/\bapple\b/i.test(p.manufacturer || "")) return true;
  if (/^\s*i(os|pados)\b/i.test(p.os_name || "")) return true;
  return /\bi(phone|pad)/i.test(`${p.model || ""} ${p.device_name || ""} ${p.name || ""}`);
}

export const iphoneMeta = () => t("iPhone · tracked by its IRK, press Setup");

// ── An iPhone's row on the Overview (both Track Your Phone cards) ──────────
// Whatever iphone_irk_guide says, an iPhone never gets the Android steps: its
// Setup opens Add a phone (renderAddPhone, Bluetooth → IRK Manager), named
// and given to its person already (companion_discover's `person`: the Home
// Assistant person whose trackers include this phone's). In Basic only Add a
// phone (views/focus.js), Advanced the IRK Manager scrolled to it. A key
// saved from this row, or from the Add a phone its Setup opened, is tied to
// this phone (device_id), and only such a key (`key_via` "phone") shows the
// row as done, with the room it is in now.

/** Whether the row's key is one saved for this very phone (not a person's other device, not a look-alike name). */
export const keyLinked = (phone) => !!phone && phone.key_via === "phone";

/** The room the key's device is in now, from the live snapshot, or "". A key's object carries its
 *  irk:… id as `key` and `canonical_id` (snapshot_builder), its rotating address as `address`. */
export function keyRoom(ctx, canonical) {
  const want = String(canonical || "").toLowerCase();
  const list = (((ctx.state.live || {}).snapshot || {}).objects || {}).list || [];
  if (!want) return "";
  const o = list.find(x => x && (String(x.canonical_id || "").toLowerCase() === want || String(x.key || "").toLowerCase() === want));
  const room = o && o.room;
  return room && room !== "unknown" && room !== "not_home" ? String(room) : "";
}

/** The done row's line: "Tracked by its key", with the room where it is heard. */
export function trackedText(ctx, phone) {
  const room = keyRoom(ctx, phone && phone.irk_canonical);
  return room ? t("Tracked by its key · in {room}", { room }) : t("Tracked by its key");
}

/** What the Add IRK help says on an iPhone's row (never "already tracked via iBeacon"). */
export const iphoneKeyHelp = () =>
  t("An iPhone is followed by its key alone. Setup takes you through reading it once, with a key reader (an ESP32 running irk-capture) or your Mac.");

// Counted in the usage report (telemetry.EVENTS), live only; each name written out where it is sent.
const _once = new Set();
function tel(ctx, send, once = "") {
  if (once) { if (_once.has(once)) return; _once.add(once); }
  if (ctx.state.dataMode === "live" && ctx.actions.telemetryEvent) send(ctx.actions);
}
const SAVED = {
  capture: (a) => a.telemetryEvent("phone_key_saved_capture"),
  manager: (a) => a.telemetryEvent("phone_key_saved_manager"),
  overview: (a) => a.telemetryEvent("phone_key_saved_overview"),
  settings: (a) => a.telemetryEvent("phone_key_saved_settings"),
  settings_found: (a) => a.telemetryEvent("phone_key_saved_settings_found"),
  card: (a) => a.telemetryEvent("phone_key_saved_card"),
};

/** A phone row's name (both Track Your Phone cards, and Add a phone opened from the row): whose it is beside what
 *  the phone calls itself, so two called "iPhone" tell apart (companion_discover's person_name; none when no one, or
 *  more than one, has it). Not said again when the name already has the person's name as whole words ("Jordan's
 *  iPad"; "Samsung" is not "Sam"). */
export function phoneRowName(phone) {
  const name = phone.device_name || t("Phone");
  const who = phone.person_name || "";
  const words = (s) => ` ${s.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean).join(" ")} `;
  return who && !words(name).includes(words(who)) ? `${name} — ${who}` : name;
}

/** Add a phone for this phone: named and given to its person already. */
export function openIphoneSetup(ctx, phone) {
  const p = phone || {};
  leaveAddPhone(ctx);                     // a key reader this page armed is let go first, its unsaved keys with it
  // deviceId: a key saved from Add a phone is tied to this phone (irk_offer_save device_id); rowName: what the row
  // calls it (phoneRowName: "iPhone — Jordan"), for the title, the name and the Mac way's "This key belongs to …" (a pasted key
  // may be another of the owner's devices). nameTyped: the name is the row's until the person types one.
  const rowName = phoneRowName(p);
  ctx.state._irkCapture = { name: p.device_name ? rowName : "", nameTyped: false, person: String(p.person || ""), deviceId: String(p.device_id || ""),
    rowName, kind: "iphone", way: "", offers: [], done: "" };
  ctx.state._iphoneSetup = true;          // the IRK Manager draws its phone wizard, whatever its switches say,
                                          // until another screen is opened (panel.js clears it)
  ctx.state._iphoneSetupScroll = true;    // Advanced: scrolled to Add a phone once it is drawn
  tel(ctx, (a) => a.telemetryEvent("phone_key_row_setup"));
  FOCUS.openFocus(ctx, FOCUS.part("iphoneCapture", { title: t("Track {name}", { name: rowName }) }));
}

/** An iPhone row's button: Setup, or the done look when its key is linked. */
export function iphoneRowButton(ctx, phone, btn) {
  if (keyLinked(phone)) {
    btn.textContent = "\u2713 " + t("Tracked by its key");
    btn.disabled = true;
    btn.setAttribute("data-phone-key", "done");
    btn.style.color = "#4ade80";
    btn.style.borderColor = "#065f46";
    tel(ctx, (a) => a.telemetryEvent("phone_key_row_done"), "row_done");
    return btn;
  }
  btn.textContent = t("Setup");
  btn.setAttribute("data-phone-key", "setup");
  btn.style.color = "#f59e0b";
  btn.style.borderColor = "#92400e";
  btn.addEventListener("click", () => openIphoneSetup(ctx, phone));
  return btn;
}

/** An iPhone row's line under its name. */
export const iphoneRowMeta = (ctx, phone) => {   // the model by the name it is sold under ("iPhone 17", not "iPhone18,3")
  const model = phone ? (phone.model_name || phone.model || "") : "";
  return (model ? model + " · " : "") + (keyLinked(phone) ? trackedText(ctx, phone) : iphoneMeta());
};

// ── A key's name and whose it is, wherever a key is saved ───────────────────

/** The Home Assistant people, [[person.x, their name]], sorted. */
export function peopleOf(ctx) {
  const states = (ctx.hass && ctx.hass.states) || {};
  return Object.keys(states).filter(e => e.startsWith("person.")).sort()
    .map(e => [e, String(((states[e] || {}).attributes || {}).friendly_name || e)]);
}

/** The "whose is it" picker: nobody in particular, or one of the people. */
export function personPicker(ctx, value, attrs = {}) {
  const { el } = ctx.helpers;
  const sel = el("select", { class: "input", ...attrs });
  for (const [v, label] of [["", t("Nobody in particular")], ...peopleOf(ctx)]) {
    const o = el("option", { value: v }, label);
    if (v === (value || "")) o.setAttribute("selected", "");
    sel.appendChild(o);
  }
  sel.value = value || "";
  return sel;
}

/** A name box and the person picker, for a save that had neither: {node, name(), person()}. */
export function keyFields(ctx, { name = "", person = "", style = "" } = {}) {
  const { el } = ctx.helpers;
  const nameInp = el("input", { class: "input", type: "text", "data-key-field": "name", placeholder: t("Name, e.g. Sam's iPhone"), style: "flex:1;min-width:140px;" + style });
  nameInp.value = name || "";
  const sel = personPicker(ctx, person, { "data-key-field": "person", style });
  const node = el("span", { "data-key-fields": "", style: "display:inline-flex;gap:6px;flex-wrap:wrap;align-items:center" });
  node.appendChild(nameInp);
  node.appendChild(sel);
  return { node, name: () => String(nameInp.value || "").trim(), person: () => sel.value || "" };
}

export const noPhonesText = () =>
  t("No phones detected. Android: enable the HA Companion App with BLE Transmitter. iPhone: add its IRK instead (Bluetooth → IRK Manager).");

export const helpNoteText = () =>
  t("Not seeing your phone? Android: open the Companion app → Settings → Companion app → Manage sensors → BLE Transmitter → Enable. iPhone: there is no such setting; press Setup on its row to read its key.");

// An Android phone's BLE Transmitter reports its own settings as attributes
// of its sensor, which companion_discover passes on as phone.attributes:
// "Transmitting power" (ultraLow, low, medium, high) and "Advertise mode"
// (lowPower, balanced, lowLatency). The app starts on ultraLow and lowPower,
// which receivers barely hear. Keys and values are compared without case,
// spaces or underscores. Returns what to change, or "" when both are fine or
// not reported (an iPhone, or an app that does not say).
export function transmitterAdvice(attrs) {
  const norm = (v) => String(v ?? "").toLowerCase().replace(/[^a-z]/g, "");
  const read = (want) => {
    for (const [k, v] of Object.entries(attrs || {})) if (norm(k) === want) return norm(v);
    return "";
  };
  const power = read("transmittingpower"), mode = read("advertisemode");
  const set = [];
  if (power === "ultralow" || power === "low") set.push(t("Transmit power to High"));
  if (mode === "lowpower") set.push(t("Advertise mode to Low latency"));
  if (!set.length) return "";
  return t("Sends too weakly for receivers to hear it well. In the Companion app, open Settings → Companion app → Manage sensors → BLE Transmitter and set {what}.",
    { what: set.length > 1 ? t("{a} and {b}", { a: set[0], b: set[1] }) : set[0] });
}

// ── Add a phone: the ways that work for this house now (2026-12-29) ───────
// Android phones never come this way: they don't keep sending adverts with
// this key in the background.

export const captureAndroid = () =>
  t("For an iPhone or Apple Watch. Android phones can't be added this way: they don't keep sending this key in the background. Track an Android phone with the Companion app's BLE Transmitter instead.");

/** A key saved, counted by where and whether a person was given (the usage report). */
function countSave(ctx, person, where) {
  if (!SAVED[where]) return;
  tel(ctx, SAVED[where]);
  tel(ctx, person ? (a) => a.telemetryEvent("phone_key_person") : (a) => a.telemetryEvent("phone_key_nobody"));
}

// A saved key's device gets its name, and goes to the person picked: every
// way of saving a key on this page ends here (the IRK Manager's Add &
// validate, the Overview's Add IRK, Settings' Add IRK and Auto-detect; Add a
// phone's offers are saved on the server, irk_offer_save, the same way).
// `where` is counted with whether a person was given (the usage report).
// Returns what could not be saved, in words.
export async function linkKey(ctx, key, name, person, where = "") {
  countSave(ctx, person, where);
  const failed = [];
  try { await ctx.actions.wsCall("padspan_ha/object_label_set", { address: key, label: name }); }
  catch (_) { failed.push(t("its name")); }
  if (person) {
    // Added on the server to who carries what as it is there (ws_settings.add_carried), never this page's copy sent
    // whole: another page open meanwhile (the wall screen) drops nothing, nor is anything it saved dropped here.
    try {
      const r = await ctx.actions.wsCall("padspan_ha/atlas_carries_add", { person, key });
      if (ctx.state.settings && r && r.atlas_3d_carries) ctx.state.settings.atlas_3d_carries = r.atlas_3d_carries;
      // Settings keeps a few things a person carries (ws_settings CARRIES_MAX_EACH): one past that is dropped there.
      if (!(r && r.carried)) failed.push(t("whose it is"));
    } catch (_) { failed.push(t("whose it is")); }
  }
  return failed;
}

/** padspan_ha/irk_add, the one way the panel sends it. A backend from before device_id and follow (a panel updated
 *  before Home Assistant restarted) refuses fields it doesn't know (invalid_format): then once more without them, so
 *  the key is still saved, only not tied to its phone. A key followed on the server is followed here too, at once. */
export async function irkAdd(ctx, msg) {
  let r;
  try {
    r = await ctx.actions.wsCall("padspan_ha/irk_add", msg);
  } catch (e) {
    if (!(e && e.code === "invalid_format" && ("device_id" in msg || "follow" in msg || "tie" in msg))) throw e;
    const { device_id: _d, follow: _f, tie: _t, ...older } = msg;
    try {
      r = await ctx.actions.wsCall("padspan_ha/irk_add", older);
    } catch (e2) {
      // A key it already has can only be made this phone's by the updated backend: Home Assistant's restart.
      if (_t && e2 && e2.code === "duplicate") {
        throw Object.assign(new Error(t("Home Assistant has not restarted since PadSpan's update: restart it, then try again.")), { code: "needs_restart" });
      }
      throw e2;
    }
  }
  if (r && r.followed && r.canonical_id) {
    if (typeof ctx.actions.followedNoted === "function") ctx.actions.followedNoted(r.canonical_id);
    else if (ctx.state.followedAddrs && ctx.state.followedAddrs.add) ctx.state.followedAddrs.add(String(r.canonical_id).toUpperCase());
  }
  return r;
}

/** What a save says of a key PadSpan already had (irk_add's `already`): now this phone's, or it already was; and,
 *  with a name typed for it (renamed), its new name. */
export const alreadyText = (r, name, renamed = "") => {
  const said = (r && r.tied === "already")
    ? t("✓ This key was already this phone's (“{name}”).", { name })
    : t("✓ PadSpan already had this key, as “{name}”: it is now this phone's.", { name });
  return renamed && renamed !== name ? said + " " + t("Now named “{name}”.", { name: renamed }) : said;
};

/** "Could not save its name or whose it is.", from what linkKey could not save; "" when it saved all. */
export const linkFailedText = (failed) => (failed && failed.length)
  ? t("Could not save {what}.", { what: failed.length > 1 ? t("{a} or {b}", { a: failed[0], b: failed[1] }) : failed[0] }) : "";

/** What an iPhone key reader's save (irk_offer_save) could not do, in linkKey's words; "" when it did it all. */
export const offerFailedText = (r) => {
  const words = { name: t("its name"), carries: t("whose it is"), tracker: t("the person's tracker") };
  return linkFailedText([...new Set(((r && r.could_not) || []).map(k => words[k]).filter(Boolean))]);
};

/** Where a house with no key reader yet gets one: the installer page (site/guides/iphone-key-reader). */
export const KEY_READER_PAGE = "https://padspan.traks.ca/guides/iphone-key-reader/";

// What Add a phone keeps across redraws, in ctx.state._irkCapture: the name and person typed (nameTyped: the name is
// the row's until one is typed), the phone the row's Setup was for (deviceId), iPhone or Apple Watch (kind), the way
// picked (way: "" the choice, "reader", "mac"), the boards key_reader_state listed (boards: undefined until asked),
// the key reader's board (boardId, board), until when it is armed (armedUntil), the offers this view got and hasn't
// saved (offers; before: the ones there before it opened, never this view's), and what the last save said (done).
const ARM_MINUTES = 10;
const POLL_MS = 2000;                 // the live line, from key_reader_state, while the key reader's steps are open
const REARM_MS = 3 * 60 * 1000;       // "Add another phone" arms again when less than this is left
const SMALL = "font-size:12px;line-height:1.55";

/** The board's name as the phone lists it ("IRK HR 7F3A"), else its Home Assistant name. */
export const boardName = (b) => String((b && (b.ble_name || b.name)) || "IRK Capture");

/** What the key reader is doing, in words, from its key_reader_state.boards entry: {key, tone, text, names}.
 *  result: what the last pairing came to, {kind: captured | no_irk | failed | reconnected, ble_name: the name the phone
 *  saw}, held until the next pairing (the board's own `result`, or what the poll saw: resultOf); null for none, left out
 *  to read it from the board's status alone. names: the board names in text, each kept on one line where it is drawn. */
export function boardLine(b, result) {
  if (!b) return { key: "gone", tone: "bad", text: t("The key reader is no longer in Home Assistant.") };
  if (b.status === "restarting") return { key: "preparing", tone: "dim", text: t("Getting the key reader ready…") };
  if (!b.online || b.status === "offline") return { key: "offline", tone: "bad", text: t("The key reader is offline: plug it in where it has Wi-Fi.") };
  if (result === undefined && ["captured", "no_irk", "failed"].includes(b.status)) result = { kind: b.status, ble_name: boardName(b) };
  // The name to tap next: none while the board takes its new one (preparing after each phone).
  const next = b.preparing ? "" : boardName(b);
  const kind = result && result.kind;
  if (kind === "captured") return { key: "captured", tone: "good", text: t("Key received ✓") };
  if (kind === "reconnected") return { key: "reconnected", tone: "ok", text: t("A phone that paired before reconnected; nothing new to save.") };
  if (kind === "no_irk") {
    // The phone lists the board under the name it paired with, never the new one: that is the one to forget.
    const old = result.ble_name || boardName(b);
    return next
      ? { key: "no_irk", tone: "bad", names: [old, next], text: t("That phone paired but didn't share its key: on it, forget “{old}” in Settings → Bluetooth, then tap “{new}”.", { old, new: next }) }
      : { key: "no_irk", tone: "bad", names: [old], text: t("That phone paired but didn't share its key: on it, forget “{old}” in Settings → Bluetooth, then wait for the key reader's new name.", { old }) };
  }
  if (kind === "failed") {
    return next
      ? { key: "failed", tone: "bad", names: [next], text: t("The pairing failed: tap “{name}” on the phone again.", { name: next }) }
      : { key: "failed", tone: "bad", text: t("The pairing failed. Getting the key reader ready for the next try…") };
  }
  if (b.preparing) return { key: "preparing", tone: "dim", text: t("Getting the key reader ready…") };
  if (b.status === "pairing" || b.status === "capturing") return { key: "pairing", tone: "info", text: t("Pairing…") };
  // A setting PadSpan could not make (board.problem): the board's entity, as Home Assistant names it, never translated.
  const what = { profile: "BLE Profile", advertising: "BLE Advertising", identity: "Refresh BLE Identity" }[b.problem];
  if (what) return { key: "problem", tone: "bad", text: t("PadSpan couldn't set the key reader's “{what}”: open its page in Home Assistant and check it's on.", { what }) };
  return { key: "waiting", tone: "plain", text: t("Waiting for a phone…") };
}

/** text into node, each of names (a board's name, "IRK HR 7F3A") kept on one line. */
function fillNamed(node, text, names = []) {
  node.textContent = "";
  const want = names.filter(Boolean);
  let rest = String(text || "");
  while (rest) {
    let at = -1, hit = "";
    for (const n of want) { const i = rest.indexOf(n); if (i >= 0 && (at < 0 || i < at)) { at = i; hit = n; } }
    if (at < 0) { node.appendChild(document.createTextNode(rest)); break; }
    if (at) node.appendChild(document.createTextNode(rest.slice(0, at)));
    const keep = document.createElement("span");
    keep.style.whiteSpace = "nowrap";
    keep.textContent = hit;
    node.appendChild(keep);
    rest = rest.slice(at + hit.length);
  }
  return node;
}

/** Where the phone pairs: an iPhone and an Apple Watch do it in different places. */
export const pairWords = (kind, name) => kind === "watch"
  ? t("On the watch, open Settings → Bluetooth and tap “{name}” under Health Devices.", { name })
  : t("On the iPhone, open Settings → Bluetooth and tap “{name}”, then Pair. Not listed? Turn Bluetooth off and on again on the iPhone.", { name });

/** Keychain Access's steps on the Mac (checked on macOS 27.3.1, 2026-12-29: the search covers every keychain; the
 *  phone entries are named by a code, Account "Public…", Where "BluetoothLE"). The paste box is the step after. */
export function macSteps() {
  return [
    t("On the Mac, open Keychain Access: press ⌘ Space and type Keychain Access. If the Passwords app is offered instead, click Open Keychain Access. If it asks for your Mac password, type it."),
    t("Type bluetooth in the search box at the top right. It searches every keychain, so there's no need to pick one in the sidebar. Nothing listed? Click iCloud (or Local Items) in the sidebar and search again."),
    t("Open the entries named with a long code (8-4-4-4-12 letters and digits), one at a time. The right ones show Account starting with Public and Where BluetoothLE. There may be several: iPhone, iPad, Apple Watch and other things paired with this Mac."),
    t("Tick Show password, type your Mac password, then select all the text in the password box (⌘ A) and copy it (⌘ C)."),
  ];
}

/** Add a phone, drawn into pathEl: the ways that work for this house now, then the steps of the one picked. */
export function renderAddPhone(ctx, pathEl) {
  const { el } = ctx.helpers;
  const S = ctx.state._irkCapture || (ctx.state._irkCapture = { name: "", person: "", kind: "iphone", way: "", offers: [], done: "" });
  if (!Array.isArray(S.offers)) S.offers = [];
  // The one way out, whichever way the owner leaves (panel.js _leaveKeySteps, Bluetooth's other tabs, Back).
  S.leave = () => leaveAddPhone(ctx, S);
  pathEl.appendChild(el("div", { class: "bt-note", "data-capture": "android", style: SMALL }, captureAndroid()));
  if (S.way === "reader") drawReader(ctx, S, pathEl);
  else if (S.way === "mac") drawMac(ctx, S, pathEl);
  else drawChoice(ctx, S, pathEl);
  return pathEl;
}

/** Let Add a phone go: the key reader this view armed is disarmed, the keys it got and didn't save are dropped, and
 *  it opens on the choice again. Its own Back, leaving the screen (pollReader), or another phone's Setup. */
export async function leaveAddPhone(ctx, S = ctx.state._irkCapture) {
  if (!S || (!S.way && !S.armedUntil && !(S.offers || []).length && S.boards === undefined)) return;   // nothing open
  S.armTicket = (S.armTicket || 0) + 1;              // an arm still on its way disarms when it comes back (startReader)
  if (S.timer) { clearTimeout(S.timer); S.timer = 0; }
  const armed = !!S.armedUntil;
  const drop = (S.offers || []).map(o => o.offer_id);
  Object.assign(S, { way: "", boards: undefined, board: null, boardId: "", armedUntil: "", ended: "", armMsg: "",
    offers: [], paste: "", pasteMsg: "", done: "", doneBad: false, pairedName: "", held: null, dismissed: "", lastStatus: "" });
  if (armed) { try { await ctx.actions.wsCall("padspan_ha/key_reader_disarm", {}); } catch (_) { /* its own timer ends it */ } }
  for (const offer_id of drop) {
    try { await ctx.actions.wsCall("padspan_ha/irk_offer_discard", { offer_id }); } catch (_) { /* dropped after 30 minutes anyway */ }
  }
}

const stepTitle = (ctx, n, text) => ctx.helpers.el("div", { style: "font-weight:700;font-size:12px;margin:12px 0 5px" }, `${n}. ${text}`);

// ── The choice ──────────────────────────────────────────────────────────────

async function loadBoards(ctx, S) {
  if (S.loading) return;
  S.loading = true;
  let r = null;
  try { r = await ctx.actions.wsCall("padspan_ha/key_reader_state", {}); } catch (_) { r = null; }   // an older backend: no boards
  S.loading = false;
  S.boards = (r && Array.isArray(r.boards)) ? r.boards : [];
  S.before = ((r && r.offers) || []).map(o => o.offer_id);
  ctx.actions.renderRooms();
}

function drawChoice(ctx, S, pathEl) {
  const { el } = ctx.helpers;
  if (S.boards === undefined) {
    loadBoards(ctx, S);
    pathEl.appendChild(el("div", { class: "muted", "data-capture": "loading", style: SMALL + ";margin-top:8px" }, t("Looking for your key reader…")));
    return;
  }
  pathEl.appendChild(el("div", { style: "font-weight:700;font-size:12px;margin:10px 0 6px" }, t("How do you want to add this phone?")));
  const boards = S.boards || [];
  const best = boards.find(b => b.online) || null;
  const choice = (way, title, recommended, text, action) => {
    const d = el("div", { "data-add-way": way, style: "padding:9px 10px;border:1px solid var(--bt-line);border-radius:8px;margin-bottom:6px" });
    const head = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-weight:700;font-size:12px" },
      [typeof title === "string" ? title : fillNamed(el("span", {}), title.text, title.names)]);
    if (recommended) head.appendChild(el("span", { class: "bt-chip good", "data-capture": "recommended" }, t("Recommended")));
    d.appendChild(head);
    d.appendChild(el("div", { class: "muted", style: SMALL + ";margin-top:3px" }, text));
    if (action) d.appendChild(el("div", { style: "margin-top:6px" }, [action]));
    pathEl.appendChild(d);
  };
  for (const b of boards) {
    const title = { text: t("Your key reader “{name}”", { name: boardName(b) }), names: [boardName(b)] };
    if (b.online) {
      const use = el("button", { class: "btn tiny bt-btn-info", "data-capture": "use-reader", "data-board": b.board_id }, t("Use it"));
      use.addEventListener("click", () => { Object.assign(S, { way: "reader", boardId: b.board_id, board: b, done: "", armMsg: "" }); ctx.actions.renderRooms(); });
      // A board PadSpan is restarting (its last use put back): online, offered; Start waits for it (key_reader_arm).
      const ready = b.status === "restarting" ? " " + t("It's restarting after its last use: Start gets it ready.") : "";
      // What its last use changed and PadSpan couldn't put back (problem "restore": the board was away): the next
      // Start carries it over, and that arming's end puts it back (ws_key_reader._put_back).
      const owed = b.problem === "restore" ? " " + t("PadSpan couldn't put the key reader's settings back after its last use. Use it and press Start: they go back when you're done.") : "";
      choice("reader", title, b === best, t("For any iPhone or Apple Watch, yours or a visitor's: it pairs with the key reader once.") + ready + owed, use);
    } else {
      const when = b.offline_since ? new Date(b.offline_since).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
      choice("reader-offline", title, false, when ? t("Offline since {when}: plug it in where it has Wi-Fi.", { when }) : t("Offline: plug it in where it has Wi-Fi."), null);
    }
  }
  const mac = el("button", { class: "btn tiny bt-btn-info", "data-capture": "use-mac" }, t("Use it"));
  mac.addEventListener("click", () => { Object.assign(S, { way: "mac", done: "", pasteMsg: "" }); ctx.actions.renderRooms(); });
  choice("mac", t("Your Mac"), false, macWho(), mac);
  const page = el("a", { href: KEY_READER_PAGE, target: "_blank", rel: "noopener noreferrer", class: "bt-link", "data-capture": "get-reader", style: "font-size:12px" }, t("Open the key reader page"));
  choice("make", t("Make a key reader"), !boards.length,
    t("A small, inexpensive ESP32 board, installed from your computer's browser in a few minutes.") + " " + t("It needs a computer once: an iPhone can't install it."), page);
}

const macWho = () => t("For your own iPhone, iPad or Apple Watch: only devices on the same Apple Account as your Mac (or paired with it).") + " "
  + t("Someone else's phone needs the key reader.");

// ── What both ways share: Back, the name and person, the offers and Save ────

function drawBack(ctx, S, pathEl) {
  const back = ctx.helpers.el("button", { class: "btn tiny", "data-capture": "back", style: "margin-top:8px" }, t("← Other ways"));
  back.addEventListener("click", async () => { back.disabled = true; await leaveAddPhone(ctx, S); ctx.actions.renderRooms(); });
  pathEl.appendChild(back);
}

// Name and person come first, so the key lands named and linked: saved under the name typed, the device labelled
// with it, and, with a person picked, added to what that person carries (irk_offer_save does all three).
function drawWho(ctx, S, pathEl, n) {
  const { el } = ctx.helpers;
  pathEl.appendChild(stepTitle(ctx, n, t("Its name, and whose it is")));
  pathEl.appendChild(el("div", { style: SMALL + ";margin-bottom:5px", "data-capture": "consent" }, phoneConsent()));
  const who = el("div", { style: "display:flex;gap:6px;flex-wrap:wrap" });
  const nameInp = el("input", { class: "input", type: "text", "data-capture": "name", placeholder: t("Name, e.g. Sam's iPhone"), style: "flex:1;min-width:160px" });
  nameInp.value = S.name || "";
  nameInp.addEventListener("input", () => { S.name = nameInp.value; S.nameTyped = true; });
  const sel = personPicker(ctx, S.person, { "data-capture": "person" });
  sel.addEventListener("change", () => { S.person = sel.value; });
  who.appendChild(nameInp);
  who.appendChild(sel);
  pathEl.appendChild(who);
}

/** The line a save leaves, and the offers this view got, each with its Save. device(): where they came from, when drawn. */
function drawOffers(ctx, S, pathEl, device) {
  const { el } = ctx.helpers;
  const msg = el("div", { "data-capture": "msg", style: "font-size:12px;margin-top:7px;min-height:16px" });
  const keys = el("div", { "data-capture": "keys" });
  pathEl.appendChild(msg);
  pathEl.appendChild(keys);
  S._els = { ...(S._els || {}), msg, keys, device };
  paintOffers(ctx, S);
}

function paintOffers(ctx, S) {
  const { msg, keys, device } = S._els || {};
  if (!msg) return;
  const { el } = ctx.helpers;
  msg.style.color = S.doneBad ? "var(--bt-bad)" : "var(--bt-good)";
  msg.textContent = S.done || "";
  keys.textContent = "";
  for (const o of S.offers || []) {
    const from = o.name_hint || device();
    const row = el("div", { "data-capture-offer": o.offer_id, style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px;font-size:12px" });
    row.appendChild(el("span", {}, o.verified ? t("A key from “{device}”, heard right now", { device: from }) : t("A key from “{device}”", { device: from })));
    if (o.already_saved_as !== undefined) {
      // A key PadSpan already has: Save names it again and gives it to the person picked, nothing added twice
      // (irk_offer_save, ws_irk.add_key's `again`).
      row.appendChild(el("span", { class: "muted" }, t("PadSpan already has this key as “{name}”. Saving names it again.", { name: o.already_saved_as || from })));
    }
    if (macTieAsked(ctx, S)) {
      // A key from the Keychain may be the owner's iPad or Watch: it is the row's phone only when the owner says so.
      const box = el("input", { type: "checkbox", "data-capture": "offer-tie" });
      box.checked = !!o.tie;
      box.addEventListener("change", () => { o.tie = !!box.checked; });
      row.appendChild(el("label", { style: "display:inline-flex;gap:5px;align-items:center;cursor:pointer" },
        [box, t("This key belongs to {name}", { name: S.rowName || "iPhone" })]));
    }
    const out = el("div", { style: "font-size:12px;width:100%" });
    const b = el("button", { class: "btn tiny bt-btn-accent", "data-capture": "offer-save" }, t("Save"));
    b.addEventListener("click", () => saveOffer(ctx, S, o, out, b));
    row.appendChild(b);
    row.appendChild(out);
    keys.appendChild(row);
  }
}

/** The Mac way opened from a phone's row: each offer asks whether it is that phone. */
const macTieAsked = (ctx, S) => S.way === "mac" && !!ctx.state._iphoneSetup && !!S.deviceId;

// An offer is saved on the server by its offer_id (ws_key_reader.py irk_offer_save): into PadSpan's key store, named,
// given to the person picked, and tied to the phone whose row's Setup opened Add a phone (while it is open, panel.js
// clears it on leaving): the key reader's when it is that phone being paired (not a watch); the Mac's only when the
// owner ticked "This key belongs to …" on its row, as a key from the Keychain may be another of their devices. Untied, it is
// followed only for a person picked.
async function saveOffer(ctx, S, o, outEl, btn) {
  const name = String(S.name || "").trim();
  if (!name) { outEl.style.color = "var(--bt-ok)"; outEl.textContent = t("Type its name first (step 1)."); return; }
  const person = S.person;
  const deviceId = S.way === "mac" ? (macTieAsked(ctx, S) && o.tie ? S.deviceId : "")
    : ctx.state._iphoneSetup && S.kind === "iphone" ? (S.deviceId || "") : "";
  btn.disabled = true;
  try {
    const r = await ctx.actions.wsCall("padspan_ha/irk_offer_save", { offer_id: o.offer_id, name, follow: !!(deviceId || person),
      ...(person ? { person_entity_id: person } : {}), ...(deviceId ? { device_id: deviceId } : {}) });
    countSave(ctx, person, "capture");
    const why = offerFailedText(r);
    const later = r && r.tracker === "when_heard" ? " " + t("The person gets its tracker once PadSpan hears the phone.") : "";
    S.done = "✓ " + t("Saved “{name}”.", { name }) + (why ? " " + why : "") + later;
    S.doneBad = !!why;   // saved, but its name or whose it is wasn't: not green
    S.name = ""; S.nameTyped = false; S.person = ""; S.deviceId = "";
    S.offers = (S.offers || []).filter(x => x.offer_id !== o.offer_id);
    S.before = [...(S.before || []), o.offer_id];      // saved: never this view's to drop, nor offered again
    ctx.state._irkPanelStatus = null;
    ctx.actions.renderRooms();
  } catch (e) {
    btn.disabled = false;
    outEl.style.color = "var(--bt-bad)";
    outEl.textContent = ctx.helpers.errorText ? ctx.helpers.errorText(e) : ((e && e.message) || "");
  }
}

// ── The key reader ──────────────────────────────────────────────────────────

function drawReader(ctx, S, pathEl) {
  const { el } = ctx.helpers;
  drawBack(ctx, S, pathEl);
  drawWho(ctx, S, pathEl, 1);

  pathEl.appendChild(stepTitle(ctx, 2, t("iPhone or Apple Watch?")));
  const kinds = el("div", { style: "display:flex;gap:6px;margin-bottom:6px" });
  for (const [k, label] of [["iphone", "iPhone"], ["watch", "Apple Watch"]]) {
    const b = el("button", { class: "btn tiny" + (S.kind === k ? " bt-btn-info" : ""), "data-capture-kind": k, "aria-pressed": String(S.kind === k) }, label);
    b.addEventListener("click", () => { S.kind = k; ctx.actions.renderRooms(); });
    kinds.appendChild(b);
  }
  pathEl.appendChild(kinds);

  pathEl.appendChild(stepTitle(ctx, 3, t("Pair it with the key reader")));
  if (!S.armedUntil) {
    const start = el("button", { class: "btn inline bt-btn-info", "data-capture": "start" }, t("Start"));
    start.addEventListener("click", () => startReader(ctx, S, start));
    pathEl.appendChild(start);
    // Its 10 minutes up, or stopped otherwise (another page's Disarm, a restart): said as it is.
    const said = S.armMsg || (S.ended === "time" ? t("PadSpan stopped waiting after 10 minutes. Press Start to try again.")
      : S.ended ? t("The key reader stopped waiting. Press Start to start again.") : "");
    if (said) pathEl.appendChild(el("div", { "data-capture": "arm-msg", style: SMALL + ";margin-top:6px;color:var(--bt-" + (S.armMsg ? "bad" : "ok") + ")" }, said));
  } else {
    const line = el("div", { "data-capture": "status", style: "font-size:13px;font-weight:600;margin:4px 0" });
    const pair = el("div", { "data-capture": "pair", style: "font-size:13px;line-height:1.55;font-weight:600" });   // the line people act on
    pathEl.appendChild(line);
    pathEl.appendChild(pair);
    S._els = { ...(S._els || {}), line, pair };
    paintLine(S);
  }
  // The name the phone paired with (the board takes a new one after each phone).
  drawOffers(ctx, S, pathEl, () => S.pairedName || boardName(S.board));
  if (S.done) {
    const another = el("button", { class: "btn inline", "data-capture": "another", style: "margin-top:6px" }, t("Add another phone"));
    another.addEventListener("click", () => {
      S.done = ""; S.doneBad = false;
      const r = resultOf(S);                        // "Key received ✓" was the last phone's
      S.dismissed = (r && r.at) || ""; S.held = null;
      if (!(Date.parse(S.armedUntil || "") - Date.now() > REARM_MS)) startReader(ctx, S, another);
      else ctx.actions.renderRooms();
    });
    pathEl.appendChild(another);
  }
  pathEl.appendChild(el("div", { class: "muted", "data-capture": "footnote", style: "font-size:11px;line-height:1.5;margin-top:10px" },
    t("You can remove the pairing on the phone afterwards; PadSpan doesn't need it.")));
  keepPolling(ctx, S);
}

/** What the last pairing came to, held until the next one: the board's own `result` (a server that keeps it), else
 *  what the poll saw (heldFromStatus); none once "Add another phone" was pressed after it. */
function resultOf(S) {
  const b = S.board;
  if (!b) return null;
  const r = ("result" in b) ? (b.result || null) : (S.held || null);
  return r && S.dismissed && String(r.at || "") === S.dismissed ? null : r;
}

// An older server keeps no result: a status the poll sees turn captured, no_irk or failed is held, with the name the
// phone paired with, until the next pairing.
function heldFromStatus(S) {
  const b = S.board;
  if (!b || "result" in b) return;
  const st = b.status || "";
  if (st === "pairing" || st === "capturing") { S.held = null; S.dismissed = ""; if (b.ble_name) S.pairedName = b.ble_name; }
  else if (st !== S.lastStatus && ["captured", "no_irk", "failed"].includes(st)) {
    S.held = { kind: st, ble_name: S.pairedName || b.ble_name || "", at: String(Date.now()) };
  }
  S.lastStatus = st;
}

function paintLine(S) {
  const { line, pair } = S._els || {};
  if (!line) return;
  const L = boardLine(S.board, resultOf(S));
  line.setAttribute("data-status", L.key);
  line.style.color = L.tone === "plain" ? "" : `var(--bt-${L.tone})`;
  fillNamed(line, L.text, L.names);
  // Where to tap: not while the board gets ready or takes its new name, nor while it is away, nor beside a line that
  // says where already.
  const name = boardName(S.board);
  if (["preparing", "offline", "gone", "no_irk", "failed"].includes(L.key) || (S.board && S.board.preparing)) pair.textContent = "";
  else fillNamed(pair, pairWords(S.kind, name), [name]);
}

// Arms the board: PadSpan prepares it (its profile, advertising, a new identity) and watches it for a phone's key.
async function startReader(ctx, S, btn) {
  if (btn) btn.disabled = true;
  Object.assign(S, { armMsg: "", ended: "", done: "", doneBad: false, held: null, dismissed: "", lastStatus: "", pairedName: "" });
  // Left while the arm is on its way (leaveAddPhone moves the ticket on): the board it armed is disarmed at once, or it
  // would wait its 10 minutes with nobody watching.
  const ticket = S.armTicket = (S.armTicket || 0) + 1;
  try {
    const r = await ctx.actions.wsCall("padspan_ha/key_reader_arm", { board_id: S.boardId, minutes: ARM_MINUTES });
    if (S.armTicket !== ticket || S.way !== "reader") {
      try { await ctx.actions.wsCall("padspan_ha/key_reader_disarm", {}); } catch (_) { /* its own timer ends it */ }
      return;
    }
    S.armedUntil = (r && r.armed_until) || new Date(Date.now() + ARM_MINUTES * 60000).toISOString();
    if (r && r.board) S.board = r.board;
  } catch (e) {
    if (S.armTicket !== ticket) return;             // left meanwhile: nothing to say
    S.armedUntil = "";
    const code = e && e.code;
    S.armMsg = code === "board_offline" ? t("The key reader is offline: plug it in where it has Wi-Fi.")
      : code === "not_found" ? t("The key reader is no longer in Home Assistant.")
      : (ctx.helpers.errorText ? ctx.helpers.errorText(e) : ((e && e.message) || ""));
  }
  ctx.actions.renderRooms();
}

function keepPolling(ctx, S) {
  if (S.timer || S.way !== "reader" || !S.armedUntil) return;
  S.timer = setTimeout(() => pollReader(ctx, S), POLL_MS);
}

// Every 2 s while the key reader's steps are open and armed: the board's state and the offers. Another screen (or
// another tab of Bluetooth, or another phone's Setup) lets it go.
async function pollReader(ctx, S) {
  S.timer = 0;
  if (S.way !== "reader" || !S.armedUntil) return;
  const st = ctx.state;
  if (st._irkCapture !== S || st.view !== "bluetooth" || st.btTab !== "irk_panel") { await leaveAddPhone(ctx, S); return; }
  let r = null;
  try { r = await ctx.actions.wsCall("padspan_ha/key_reader_state", {}); } catch (_) { /* the next poll asks again */ }
  if (S.way !== "reader" || !S.armedUntil) return;           // left while it asked
  if (r) {
    const boards = Array.isArray(r.boards) ? r.boards : [];
    S.board = boards.find(b => b.board_id === S.boardId) || null;
    heldFromStatus(S);
    // This board's captures only (a server from before `source`: every offer since it opened).
    const before = new Set(S.before || []);
    const was = S.offers.map(o => o.offer_id).join();
    S.offers = (Array.isArray(r.offers) ? r.offers : []).filter(o => !before.has(o.offer_id)
      && (o.source === undefined || (o.source === "irk_capture" && o.board_id === S.boardId)));
    if (S.offers.map(o => o.offer_id).join() !== was) paintOffers(ctx, S);
  }
  const timeUp = !(Date.parse(S.armedUntil) > Date.now());
  if ((r && r.armed === false) || timeUp) {
    S.armedUntil = ""; S.ended = timeUp ? "time" : "stopped";
    ctx.actions.renderRooms();
    return;
  }
  paintLine(S);
  keepPolling(ctx, S);
}

// ── The Mac ─────────────────────────────────────────────────────────────────

function drawMac(ctx, S, pathEl) {
  const { el } = ctx.helpers;
  drawBack(ctx, S, pathEl);
  pathEl.appendChild(el("div", { class: "bt-note info", "data-capture": "mac-who", style: SMALL + ";margin-top:8px" }, macWho()));
  drawWho(ctx, S, pathEl, 1);

  pathEl.appendChild(stepTitle(ctx, 2, t("Copy the key from Keychain Access on the Mac")));
  const ol = el("ol", { class: "muted", "data-capture": "mac-steps", style: SMALL + ";margin:0;padding-left:18px" });
  for (const s of macSteps()) ol.appendChild(el("li", { style: "margin-bottom:3px" }, s));
  pathEl.appendChild(ol);

  pathEl.appendChild(stepTitle(ctx, 3, t("Paste it here")));
  pathEl.appendChild(el("div", { class: "muted", style: SMALL + ";margin-bottom:5px" },
    t("PadSpan finds the key in it and says whether it hears that phone right now. Not a phone key? Try the next entry.")));
  const box = el("textarea", { class: "input", "data-capture": "paste", rows: "5", maxlength: "8000", spellcheck: "false",
    placeholder: t("Paste everything from the password box"), style: "width:100%;box-sizing:border-box;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11px" });
  box.value = S.paste || "";
  box.addEventListener("input", () => { S.paste = box.value; });
  pathEl.appendChild(box);
  const read = el("button", { class: "btn inline bt-btn-info", "data-capture": "read", style: "margin-top:6px" }, t("Read the key"));
  const said = el("div", { "data-capture": "paste-msg", style: SMALL + ";margin-top:6px;min-height:16px;color:var(--bt-" + (S.pasteTone || "dim") + ")" }, S.pasteMsg || "");
  read.addEventListener("click", () => readPasted(ctx, S, box, read, said));
  pathEl.appendChild(read);
  pathEl.appendChild(said);
  drawOffers(ctx, S, pathEl, () => "Keychain Access");
}

// The text pasted from the password box, read on the server (irk_offer_text: the Keychain's plist, or a key in any
// form) and offered like a key reader's, so the key goes no further than Home Assistant.
async function readPasted(ctx, S, box, btn, said) {
  const text = String(box.value || "").trim();
  if (!text) { said.style.color = "var(--bt-ok)"; said.textContent = t("Paste the text from the password box first."); return; }
  btn.disabled = true;
  said.style.color = "var(--bt-dim)";
  said.textContent = t("Reading…");
  try {
    const r = await ctx.actions.wsCall("padspan_ha/irk_offer_text", { text });
    const o = { offer_id: r.offer_id, name_hint: "", verified: !!r.verified, matched_count: r.matched_count || 0,
      ...(r.already_saved_as !== undefined ? { already_saved_as: r.already_saved_as } : {}) };
    S.offers = [o, ...S.offers.filter(x => x.offer_id !== o.offer_id)];
    S.paste = ""; S.done = ""; S.doneBad = false;
    S.pasteTone = r.verified ? "good" : "ok";
    S.pasteMsg = r.verified ? t("Read ✓ PadSpan hears this phone right now.") : t("PadSpan doesn't hear this phone right now; you can still save it.");
  } catch (e) {
    const code = e && e.code;
    S.pasteTone = "bad";
    S.pasteMsg = code === "invalid" ? t("That entry has no phone key: try the next one with Public under Account.")
      : code === "not_an_irk" ? t("That's a beacon's ID, not a phone key: try the next entry with Public under Account.")
      : code === "unknown_command" ? t("Home Assistant has not restarted since PadSpan's update: restart it, then try again.")
      : (ctx.helpers.errorText ? ctx.helpers.errorText(e) : ((e && e.message) || ""));
    S.paste = box.value;                                   // kept to try again, the next entry's text pasted over it
  }
  btn.disabled = false;
  said.style.color = `var(--bt-${S.pasteTone})`;
  said.textContent = S.pasteMsg;
  ctx.actions.renderRooms();
}
