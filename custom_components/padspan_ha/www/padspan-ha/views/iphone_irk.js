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
// gets the Android steps, and its Setup opens the key reader's steps.
//
// The ways of getting the key are the ones PadSpan already documents: the
// IRK Capture ESP32 (its steps, renderCaptureSteps, are the phone wizard's
// first path) and a Mac (the Terminal command, and the Keychain way in
// Settings → Tracking → Phones and guest tags → Phone Tracking (Private BLE)
// → Detailed Setup Guide, settings.js). The iPhone path writes
// nothing: its check is padspan_ha/irk_validate, which only tests the key
// against the air. The capture steps save the key the person chose to save.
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

export const MAC_IRK_COMMAND =
  "sudo defaults read /private/var/root/Library/Preferences/com.apple.bluetoothd.plist";

export function iphoneIrkSteps() {
  return [
    t("Get the iPhone's IRK (Identity Resolving Key). Either pair the iPhone with an ESP32 running DerekSeaman's irk-capture (github.com/DerekSeaman/irk-capture): Bluetooth → IRK Manager → “I have an IRK Capture ESP32” takes you through it and saves the key; or, on a Mac signed into the same iCloud account, run {command} and copy the IRK under the iPhone's name (Settings → Tracking → Phones and guest tags → Phone Tracking (Private BLE) → Detailed Setup Guide has the Keychain way too).",
      { command: MAC_IRK_COMMAND }),
    t("Add it in Home Assistant: Settings → Devices & services → Add integration → Private BLE Device, and paste the IRK. PadSpan picks it up from there within a minute."),
    t("Check it resolves: with the iPhone awake near a scanner, it shows in Bluetooth → IRK Manager → Registered IRK devices and the Resolved count goes up. “Test only” there checks a key without saving it."),
  ];
}

export const iphoneMeta = () => t("iPhone · tracked by its IRK, press Setup");

// ── An iPhone's row on the Overview (both Track Your Phone cards) ──────────
// Whatever iphone_irk_guide says, an iPhone never gets the Android steps: its
// Setup opens the key reader's steps (renderCaptureSteps, Bluetooth → IRK
// Manager), named and given to its person already (companion_discover's
// `person`: the Home Assistant person whose trackers include this phone's).
// In Basic only those steps (views/focus.js), Advanced the IRK Manager
// scrolled to them. A key saved from this row, or from the steps its Setup
// opened, is tied to this phone (irk_add's device_id), and only such a key
// (`key_via` "phone") shows the row as done, with the room it is in now.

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
  t("An iPhone is followed by its key alone. Setup takes you through reading it once with a key reader (an ESP32 running irk-capture).");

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

/** The key reader's steps for this phone: named and given to its person already. */
export function openIphoneSetup(ctx, phone) {
  const p = phone || {};
  // deviceId: a key saved from these steps is tied to this phone (irk_add device_id).
  // nameTyped: the name is the row's until the person types one; a key PadSpan already has keeps its own name then.
  ctx.state._irkCapture = { name: String(p.device_name || ""), nameTyped: false, person: String(p.person || ""), deviceId: String(p.device_id || ""),
    kind: "iphone", found: null, devices: [], done: "" };
  ctx.state._iphoneSetup = true;          // the IRK Manager draws its phone wizard, whatever its switches say,
                                          // until another screen is opened (panel.js clears it)
  ctx.state._iphoneSetupScroll = true;    // Advanced: scrolled to the steps once they are drawn
  tel(ctx, (a) => a.telemetryEvent("phone_key_row_setup"));
  FOCUS.openFocus(ctx, FOCUS.part("iphoneCapture", { title: t("Track {name}", { name: p.device_name || "iPhone" }) }));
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

/** The wizard's "I have an iPhone" path: the three steps, with a read-only
 *  check that the key resolves. `apple` lists Companion apps that look like
 *  iPhones, so the path can say it spotted one. */
export function renderIphonePath(ctx, pathEl, apple = []) {
  const { el } = ctx.helpers;
  if (apple.length) {
    pathEl.appendChild(el("div", { class: "bt-note info", style: "font-size:12px;margin-bottom:8px" },
      t("Looks like an iPhone: {names}. These are the steps for it.", { names: apple.join(", ") })));
  }
  // overflow-wrap: the Mac command's long path breaks at a phone's width instead of pushing the page sideways.
  const ol = el("ol", { class: "muted", style: "font-size:12px;line-height:1.55;margin:0 0 8px;padding-left:18px;overflow-wrap:anywhere" });
  for (const s of iphoneIrkSteps()) ol.appendChild(el("li", { style: "margin-bottom:5px" }, s));
  pathEl.appendChild(ol);

  const row = el("div", { style: "display:flex;gap:6px;flex-wrap:wrap;align-items:center" });
  const inp = el("input", { class: "input", type: "text", placeholder: t("IRK (hex or base64)"), style: "flex:1;min-width:180px" });
  const btn = el("button", { class: "btn inline" }, t("Check"));
  const msg = el("div", { style: "font-size:12px;margin-top:7px;min-height:16px" });
  btn.addEventListener("click", async () => {
    const irk = String(inp.value || "").trim();
    if (!irk) { msg.style.color = "var(--bt-ok)"; msg.textContent = t("Paste the IRK first."); return; }
    btn.disabled = true; msg.style.color = "var(--bt-dim)"; msg.textContent = t("Checking…");
    try {
      const r = await ctx.actions.wsCall("padspan_ha/irk_validate", { irk_hex: irk });
      if (r.valid) {
        msg.style.color = "var(--bt-good)";
        msg.textContent = t("It resolves: {matched} of {tested} rotating addresses heard now are this iPhone.", { matched: r.matched_count, tested: r.rpa_count });
      } else if (r.not_an_irk) {
        msg.style.color = "var(--bt-bad)";
        msg.textContent = r.not_an_irk;
      } else {
        msg.style.color = "var(--bt-ok)";
        msg.textContent = t("Nothing heard right now resolves with it ({tested} tested). Wake the iPhone near a scanner and check again; if it still fails, the key is wrong.", { tested: r.rpa_count });
      }
    } catch (e) {
      msg.style.color = "var(--bt-bad)";
      msg.textContent = (e && e.message) || "Check failed";
    }
    btn.disabled = false;
  });
  row.appendChild(inp);
  row.appendChild(btn);
  pathEl.appendChild(row);
  pathEl.appendChild(msg);
  return pathEl;
}

// ── The IRK Capture ESP32, step by step (the phone wizard's first path) ─────
// Name and person come first, so the key lands named and linked: it is saved
// under the name typed (never the ESP32's own name, never "Auto-detected"),
// the device is labelled with it (which gives it its Home Assistant
// entities), and, with a person picked, it is added to what that person
// carries (settings.atlas_3d_carries: Live Aboard's People & devices, and the
// people count). An iPhone and an Apple Watch pair in different places.
// Afterwards the pairing is removed, and before the next device the ESP32
// gets a new Bluetooth identity, or the device paired before connects to it
// again. Android phones never come this way: they don't keep sending
// adverts with this key in the background.
// The keys come from padspan_ha/irk_auto_detect: what each irk-capture ESP32
// in Home Assistant holds now, and this Home Assistant's own Bluetooth bonds.

export const captureAndroid = () =>
  t("For an iPhone or Apple Watch. Android phones can't be added this way: they don't keep sending this key in the background. Track an Android phone with the Companion app's BLE Transmitter instead.");

export const CAPTURE_PAIR = {
  // irk-capture v1.7.12 starts in its Keyboard profile ("Logitech K380"), its profile for Android phones; Heart Sensor
  // is its profile for Apple devices (its README), so the steps say to set it first.
  get iphone() { return t("First, on the ESP32's page in Home Assistant, set BLE Profile to Heart Sensor: it starts as a keyboard (“Logitech K380”) and restarts when changed. Then on the iPhone, open Settings → Bluetooth and tap “IRK Capture” (“IRK HR …” after a refresh) to pair. Not listed? Turn Bluetooth off and on again on the iPhone."); },
  get watch() { return t("First, on the ESP32's page in Home Assistant, set BLE Profile to Heart Sensor: it starts as a keyboard (“Logitech K380”) and restarts when changed. Then on the watch, open Settings → Bluetooth and tap the ESP32 under Health Devices to pair."); },
};

export const CAPTURE_FORGET = {
  get iphone() { return t("On the iPhone: Settings → Bluetooth → ⓘ beside the ESP32 → Forget This Device."); },
  get watch() { return t("On the watch: Settings → Bluetooth → the ESP32 → Forget Device."); },
};

// The ESP32's own button name, as Home Assistant shows it: never translated.
export function captureNextText(refresh) {
  return t("Press “{button}” on the ESP32 in Home Assistant, so the device you just paired doesn't connect to it again. Then start again at 1.",
    { button: refresh || "Refresh BLE Identity" });
}

/** A scan's keys that can be saved, or why there are none.
 *  found, devices: irk_auto_detect's found and capture_devices. retie: the steps were opened from a phone's row, so
 *  a key PadSpan already has comes back as `known`, named, for the person to say whether it is this phone's (it may
 *  be a Watch's, or someone else's): never saved by a plain Save. */
export function captureFindings(found, devices, retie = false) {
  const fresh = (found || []).filter(f => !f.already_registered);
  if (fresh.length) return { keys: fresh, note: "" };
  const known = (found || []).find(f => f.already_registered && f.source === "irk_capture");
  if (known && retie) return { keys: [], known, note: "" };
  if (known) {
    return { keys: [], note: known.registered_as
      ? t("The key on “{device}” is one PadSpan already has (“{name}”). Do step 5, pair the next device, then look again.", { device: known.name, name: known.registered_as })
      : t("The key on “{device}” is one PadSpan already has. Do step 5, pair the next device, then look again.", { device: known.name }) };
  }
  const empty = (devices || []).find(d => !d.has_key);
  if (empty) return { keys: [], note: t("“{device}” has no key yet. Pair the device (step 2), then look again.", { device: empty.name }) };
  return { keys: [], note: t("No irk-capture ESP32 found in Home Assistant. Add it there (Settings → Devices & services → ESPHome), or paste the key from its IRK sensor below.") };
}

// A saved key's device gets its name, and goes to the person picked: every
// way of saving a key ends here (the key reader's steps, the IRK Manager's
// Add & validate, the Overview's Add IRK, Settings' Add IRK and Auto-detect).
// `where` is counted with whether a person was given (the usage report).
// Returns what could not be saved, in words.
export async function linkKey(ctx, key, name, person, where = "") {
  if (SAVED[where]) {
    tel(ctx, SAVED[where]);
    tel(ctx, person ? (a) => a.telemetryEvent("phone_key_person") : (a) => a.telemetryEvent("phone_key_nobody"));
  }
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

/** The five steps, drawn into pathEl. save(name, irk, msgEl, after, via, extra) is
 *  bluetooth.js's _addIrk: saved only if the key resolves something on the
 *  air, or the person saves it unverified; after(result) once saved. via is
 *  "irk_capture" for a key from the ESP32 (found on it, or pasted from its
 *  IRK sensor), "" for one of Home Assistant's own Bluetooth bonds. What
 *  was typed and found lives in ctx.state._irkCapture, across redraws. */
export function renderCaptureSteps(ctx, pathEl, save) {
  const { el } = ctx.helpers;
  const S = ctx.state._irkCapture || (ctx.state._irkCapture = { name: "", person: "", kind: "iphone", found: null, devices: [], done: "" });
  const small = "font-size:12px;line-height:1.55";
  const step = (n, text) => el("div", { style: "font-weight:700;font-size:12px;margin:12px 0 5px" }, `${n}. ${text}`);

  pathEl.appendChild(el("div", { class: "bt-note", "data-capture": "android", style: small }, captureAndroid()));
  // No key reader yet: the page that puts one on any spare ESP32 from the browser.
  pathEl.appendChild(el("div", { class: "muted", "data-capture": "get-reader", style: small + ";margin-top:6px" }, [
    t("No key reader yet? Put one on any spare ESP32 from your browser:") + " ",
    el("a", { href: KEY_READER_PAGE, target: "_blank", rel: "noopener noreferrer", class: "bt-link" }, t("the key reader page")),
  ]));

  // 1. Its name, and whose it is.
  pathEl.appendChild(step(1, t("Its name, and whose it is")));
  pathEl.appendChild(el("div", { style: small + ";margin-bottom:5px", "data-capture": "consent" }, phoneConsent()));
  const who = el("div", { style: "display:flex;gap:6px;flex-wrap:wrap" });
  const nameInp = el("input", { class: "input", type: "text", "data-capture": "name", placeholder: t("Name, e.g. Sam's iPhone"), style: "flex:1;min-width:160px" });
  nameInp.value = S.name;
  nameInp.addEventListener("input", () => { S.name = nameInp.value; S.nameTyped = true; });
  const sel = personPicker(ctx, S.person, { "data-capture": "person" });
  sel.addEventListener("change", () => { S.person = sel.value; });
  who.appendChild(nameInp);
  who.appendChild(sel);
  pathEl.appendChild(who);

  // 2. Pair it: an iPhone and an Apple Watch do it in different places.
  pathEl.appendChild(step(2, t("Pair it with the ESP32")));
  const kinds = el("div", { style: "display:flex;gap:6px;margin-bottom:6px" });
  for (const [k, label] of [["iphone", "iPhone"], ["watch", "Apple Watch"]]) {
    const b = el("button", { class: "btn tiny" + (S.kind === k ? " bt-btn-info" : ""), "data-capture-kind": k, "aria-pressed": String(S.kind === k) }, label);
    b.addEventListener("click", () => { S.kind = k; ctx.actions.renderRooms(); });
    kinds.appendChild(b);
  }
  pathEl.appendChild(kinds);
  pathEl.appendChild(el("div", { class: "muted", "data-capture": "pair", style: small }, CAPTURE_PAIR[S.kind] || CAPTURE_PAIR.iphone));

  // 3. Save its key, under the name from step 1.
  pathEl.appendChild(step(3, t("Save its key")));
  const findBtn = el("button", { class: "btn inline bt-btn-info", "data-capture": "find" }, t("Find the key"));
  const msg = el("div", { "data-capture": "msg", style: "font-size:12px;margin-top:7px;min-height:16px" });
  const keys = el("div", { "data-capture": "keys" });
  // tie: the person said "It's this phone's key" for a key PadSpan already has (its own name is enough then).
  const saveAs = (irk, outEl, via, tie = "") => {
    const name = String(S.name || "").trim() || tie;
    if (!name) { outEl.style.color = "var(--bt-ok)"; outEl.textContent = t("Type its name first (step 1)."); return; }
    const person = S.person;
    // Tied to the phone whose row's Setup opened these steps, while they are open (panel.js clears both on leaving),
    // and only when it is that phone being paired (not a watch). Followed on the map when it is someone's phone.
    const deviceId = ctx.state._iphoneSetup && S.kind === "iphone" ? (S.deviceId || "") : "";
    const extra = { ...(deviceId ? { device_id: deviceId } : {}), ...(deviceId || person ? { follow: true } : {}), ...(tie && deviceId ? { tie: true } : {}) };
    save(name, irk, outEl, async (r) => {
      // A key PadSpan already had keeps its own name unless the person typed one.
      const known = r && r.already ? (r.name || name) : "";
      const label = known && !S.nameTyped ? known : name;
      const failed = r && r.canonical_id ? await linkKey(ctx, r.canonical_id, label, person, "capture") : [];
      const why = linkFailedText(failed);
      // Its new name said only once it is saved (linkKey: "its name" is in failed when it wasn't).
      const renamed = failed.includes(t("its name")) ? "" : label;
      S.done = (known ? alreadyText(r, known, renamed) : "✓ " + t("Saved “{name}”.", { name })) + (why ? " " + why : "") + " " + t("Now do steps 4 and 5.");
      S.doneBad = !!why;   // saved, but its name or whose it is wasn't: not green
      S.name = ""; S.nameTyped = false; S.person = ""; S.deviceId = "";
      S.found = (S.found || []).filter(f => f.irk_hex !== irk);
      ctx.state._irkPanelStatus = null;
      ctx.actions.renderRooms();
    }, via, extra);
  };
  // A key the iPhone key reader offers (ws_key_reader.py): saved on the server by its offer_id, the way saveAs saves
  // one (irk_add, its name, the person's things), so the key itself never comes to this page.
  const saveOffer = async (o, outEl, btn) => {
    const name = String(S.name || "").trim();
    if (!name) { outEl.style.color = "var(--bt-ok)"; outEl.textContent = t("Type its name first (step 1)."); return; }
    const person = S.person;
    const deviceId = ctx.state._iphoneSetup && S.kind === "iphone" ? (S.deviceId || "") : "";
    btn.disabled = true;
    try {
      const r = await ctx.actions.wsCall("padspan_ha/irk_offer_save", { offer_id: o.offer_id, name, follow: !!(deviceId || person),
        ...(person ? { person_entity_id: person } : {}), ...(deviceId ? { device_id: deviceId } : {}) });
      // What the server could not do, in linkKey's words.
      const why = offerFailedText(r);
      const later = r && r.tracker === "when_heard" ? " " + t("The person gets its tracker once PadSpan hears the phone.") : "";
      S.done = "✓ " + t("Saved “{name}”.", { name }) + (why ? " " + why : "") + later;
      S.doneBad = !!why;
      S.name = ""; S.nameTyped = false; S.person = ""; S.deviceId = "";
      S.offers = (S.offers || []).filter(x => x.offer_id !== o.offer_id);
      ctx.state._irkPanelStatus = null;
      ctx.actions.renderRooms();
    } catch (e) {
      btn.disabled = false;
      outEl.style.color = "var(--bt-bad)";
      outEl.textContent = ctx.helpers.errorText ? ctx.helpers.errorText(e) : ((e && e.message) || "");
    }
  };
  const draw = () => {
    keys.textContent = "";
    msg.style.color = S.doneBad ? "var(--bt-bad)" : "var(--bt-good)";
    msg.textContent = S.done || "";
    if (S.found === null) return;
    const offers = S.offers || [];
    const { keys: fresh, known, note } = captureFindings(S.found, S.devices, !!(ctx.state._iphoneSetup && S.deviceId && S.kind === "iphone"));
    if (note && !offers.length) { msg.style.color = S.done ? (S.doneBad ? "var(--bt-bad)" : "var(--bt-good)") : "var(--bt-ok)"; msg.textContent = (S.done ? S.done + " " : "") + note; }
    if (known) {
      // A key PadSpan already has: named, and tied to this phone only by the person's own choice.
      const was = known.registered_as || known.name;
      const row = el("div", { "data-capture-known": "", style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px;font-size:12px" });
      row.appendChild(el("span", {}, t("PadSpan already has this key as “{name}”.", { name: was })));
      const out = el("div", { style: "font-size:12px;width:100%" });
      const b = el("button", { class: "btn tiny bt-btn-accent", "data-capture": "tie" }, t("It's this phone's key"));
      b.addEventListener("click", () => saveAs(known.irk_hex, out, "irk_capture", was));
      row.appendChild(b);
      row.appendChild(el("span", { class: "muted", style: "width:100%" }, t("Not this phone's? Do step 5, pair the next device, then look again.")));
      row.appendChild(out);
      keys.appendChild(row);
    }
    for (const f of fresh) {
      const row = el("div", { "data-capture-key": f.source || "", style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px;font-size:12px" });
      row.appendChild(el("span", {}, f.verified ? t("A key from “{device}”, heard right now", { device: f.name }) : t("A key from “{device}”", { device: f.name })));
      const out = el("div", { style: "font-size:12px;width:100%" });
      const b = el("button", { class: "btn tiny bt-btn-accent" }, t("Save"));
      b.addEventListener("click", () => saveAs(f.irk_hex, out, f.source === "irk_capture" ? "irk_capture" : ""));
      row.appendChild(b);
      row.appendChild(out);
      keys.appendChild(row);
    }
    for (const o of offers) {
      const device = o.name_hint || t("iPhone key reader");
      const row = el("div", { "data-capture-offer": o.offer_id, style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px;font-size:12px" });
      row.appendChild(el("span", {}, o.verified ? t("A key from “{device}”, heard right now", { device }) : t("A key from “{device}”", { device })));
      if (o.already_saved_as !== undefined) {
        // A key PadSpan already has: Save names it again and gives it to the person picked, nothing added twice
        // (irk_offer_save, ws_irk.add_key's `again`).
        row.appendChild(el("span", { class: "muted" }, t("PadSpan already has this key as “{name}”. Saving names it again.", { name: o.already_saved_as || device })));
      }
      const out = el("div", { style: "font-size:12px;width:100%" });
      const b = el("button", { class: "btn tiny bt-btn-accent", "data-capture": "offer-save" }, t("Save"));
      b.addEventListener("click", () => saveOffer(o, out, b));
      row.appendChild(b);
      row.appendChild(out);
      keys.appendChild(row);
    }
  };
  findBtn.addEventListener("click", async () => {
    findBtn.disabled = true;
    S.done = ""; S.doneBad = false;
    msg.style.color = "var(--bt-dim)";
    msg.textContent = t("Looking…");
    try {
      const r = await ctx.actions.wsCall("padspan_ha/irk_auto_detect", {});
      S.found = (r && r.found) || [];
      S.devices = (r && r.capture_devices) || [];
      // And what an iPhone key reader offers: none without one (or on a Home Assistant from before it).
      try {
        const kr = await ctx.actions.wsCall("padspan_ha/key_reader_state", {});
        S.offers = (kr && Array.isArray(kr.offers)) ? kr.offers : [];
      } catch (_) { S.offers = []; }
      draw();
    } catch (e) {
      msg.style.color = "var(--bt-bad)";
      msg.textContent = (e && e.message) || "Could not look for keys";
    }
    findBtn.disabled = false;
  });
  pathEl.appendChild(findBtn);
  pathEl.appendChild(msg);
  pathEl.appendChild(keys);
  const pasteRow = el("div", { style: "display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:8px" });
  const pasteInp = el("input", { class: "input", type: "text", "data-capture": "paste", placeholder: t("Or paste the key from the ESP32's IRK sensor"),
    style: "flex:1;min-width:180px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace" });
  const pasteBtn = el("button", { class: "btn inline", "data-capture": "paste-save" }, t("Save"));
  const pasteOut = el("div", { style: "font-size:12px;width:100%" });
  pasteBtn.addEventListener("click", () => {
    const v = String(pasteInp.value || "").trim();
    if (!v) { pasteOut.style.color = "var(--bt-ok)"; pasteOut.textContent = t("Paste the key first."); return; }
    saveAs(v, pasteOut, "irk_capture");
  });
  pasteRow.appendChild(pasteInp);
  pasteRow.appendChild(pasteBtn);
  pasteRow.appendChild(pasteOut);
  pathEl.appendChild(pasteRow);
  draw();

  // 4 and 5: afterwards, and before the next device.
  pathEl.appendChild(step(4, t("Once it's saved, remove the pairing")));
  pathEl.appendChild(el("div", { class: "muted", "data-capture": "forget", style: small }, CAPTURE_FORGET[S.kind] || CAPTURE_FORGET.iphone));
  pathEl.appendChild(step(5, t("Before the next device")));
  const refresh = (S.devices || []).map(d => d.refresh).find(Boolean) || "";
  pathEl.appendChild(el("div", { class: "muted", "data-capture": "next", style: small }, captureNextText(refresh)));
  return pathEl;
}
