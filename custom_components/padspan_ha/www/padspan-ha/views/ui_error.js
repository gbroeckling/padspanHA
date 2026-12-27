// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Which PadSpan module threw — or nobody.
//
// A window "error" / "unhandledrejection" listener hears EVERY error on the
// page: Home Assistant's own frontend, other cards and panels, browser
// extensions, the "ResizeObserver loop" notice. Crediting each one to the
// PadSpan tab that happened to be open is how the opt-in report came to show
// ui_error:overview on a third of installs with no way to tell whether any
// of it was ours. So an error counts only when a frame of its stack (or the
// file it was raised in) is served from PadSpan's own static path, and it is
// credited to the module that threw, not to the tab.
//
// What leaves this file is a module NAME — a view id, a helper file's base
// name, or one of panel / atlas_panel / lib / other — and, beside it, the
// kind of error and the line in that PadSpan file it was thrown from. The
// backend drops anything outside its closed lists (telemetry.py UI_ERRORS,
// ui_error_at_allowed). Never the message, never the stack, never a URL.

const _FRAME = /\/padspan_ha_static\/padspan-ha\/([A-Za-z0-9_./-]+?)\.m?js(?=[?#:)\s]|$)/g;
const _NAME = /^[a-z0-9_]{1,40}$/;
const THROTTLE_MS = 60000;
// Counted as "other", never by name: the usage report's vocabulary is kept
// clear of the tester sign-up entirely (tests/test_tester.py).
const _AS_OTHER = new Set(["tester_signup"]);

/** Map one PadSpan file path (relative to padspan-ha/, no extension) to a name. */
export function moduleName(path) {
  const p = String(path || "");
  if (p === "panel") return "panel";
  if (p === "lights_panel") return "atlas_panel";
  if (p.startsWith("lib/")) return "lib";
  const m = /^views\/([^/]+)$/.exec(p);
  if (m && _NAME.test(m[1])) return _AS_OTHER.has(m[1]) ? "other" : m[1];
  return "other";
}

// The same frames with their line: ".../views/calibration.js?b=…:1380:12".
const _FRAME_LINE = /\/padspan_ha_static\/padspan-ha\/([A-Za-z0-9_./-]+?)\.m?js(?:\?[^:)\s]*)?:(\d{1,5}):\d+/g;
// The kind of error, from the error's own constructor name; a rejected
// promise without an Error (a Home Assistant websocket error object) is a
// rejection. "patch": a live map's poll update that threw and was caught
// (reportPatchError), whatever its constructor.
export const UI_ERROR_KINDS = ["type", "reference", "range", "syntax", "rejection", "other", "patch"];

/** "type" for a TypeError, "rejection" for a rejected promise that was not an Error, … */
export function uiErrorKind(ev) {
  try {
    const e = ev && (ev.type === "unhandledrejection" ? ev.reason : ev.error);
    const n = e && typeof e === "object" ? String(e.name || "") : "";
    const k = { TypeError: "type", ReferenceError: "reference", RangeError: "range", SyntaxError: "syntax" }[n];
    if (k) return k;
    if (ev && ev.type === "unhandledrejection" && !(e instanceof Error)) return "rejection";
    return "other";
  } catch (_e) {
    return "other";
  }
}

/** "<module>:<line>" of the top-most PadSpan frame that is not lib/, or null.
 * A line in PadSpan's own code says nothing about the house it ran in. */
export function uiErrorAt(ev) {
  try {
    const e = ev && (ev.type === "unhandledrejection" ? ev.reason : ev.error);
    const text = e && typeof e === "object" ? e.stack : null;
    if (typeof text !== "string" || !text) return null;
    _FRAME_LINE.lastIndex = 0;
    let m, first = null;
    while ((m = _FRAME_LINE.exec(text))) {
      const at = moduleName(m[1]) + ":" + String(parseInt(m[2], 10));
      if (!m[1].startsWith("lib/")) return at;
      if (!first) first = at;
    }
    return first;
  } catch (_e) {
    return null;
  }
}

function _paths(text) {
  const out = [];
  if (typeof text !== "string" || !text) return out;
  _FRAME.lastIndex = 0;
  let m;
  while ((m = _FRAME.exec(text))) out.push(m[1]);
  return out;
}

/**
 * The PadSpan module an error event came from, or null when it is not ours.
 * Takes the top-most PadSpan frame; the vendored lib/ (Preact, htm) is
 * skipped when PadSpan code sits below it, because a throw inside Preact's
 * render is the view's bug, not Preact's.
 */
export function uiErrorModule(ev) {
  try {
    if (!ev) return null;
    let paths = [];
    if (ev.type === "unhandledrejection") {
      const r = ev.reason;
      paths = _paths(r && typeof r === "object" ? r.stack : null);
    } else {
      const e = ev.error;
      paths = _paths(e && typeof e === "object" ? e.stack : null);
      if (!paths.length) paths = _paths(ev.filename);
    }
    if (!paths.length) return null;
    const own = paths.find(p => !p.startsWith("lib/"));
    return moduleName(own || paths[0]);
  } catch (_e) {
    return null;   // a hostile reason object (throwing getter) is not ours to count
  }
}

// ── What a person is told when something fails (2026-11-21) ─────────────
// A toast used to show an error's own text: "FabricStore not loaded",
// "required key not provided @ data['map_id']", "Cannot read properties of
// undefined", "[object Object]" (String() of Home Assistant's error object)
// or just "3" (a lost connection). PadSpan's own refusals are sentences
// written for people (tests/test_plain_errors.py holds them to that), so
// those are shown as they are; what comes from Home Assistant's machinery or
// from a bug on this page gets a plain line that says what to do.
// Both in the panel's language (views/i18n.js): these lines through t(), and
// PadSpan's own sentences from the server by their exact English or by the
// template a refusal sent beside it (serverText, i18n/<lang>/server.json).
// If i18n.js can't load, English.
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const I18N = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`)).catch(() => null);
const t = (s) => (I18N ? I18N.t(s) : s);
export const ERROR_WORDS = Object.freeze({
  get connection() { return t("The connection to Home Assistant was lost. Wait a moment and try again."); },
  get network() { return t("PadSpan couldn't be reached over the network. Check the connection and try again."); },
  get restart() { return t("This page and the PadSpan on Home Assistant don't match. Refresh the page; if that doesn't help, restart Home Assistant."); },
  get sent() { return t("PadSpan couldn't use what this page sent. Refresh the page and try again."); },
  get server() { return t("Something went wrong in PadSpan. Try again; if it keeps happening, Health → Open Diagnostics has a report to send."); },
  get page() { return t("Something went wrong on this page. Refresh it and try again."); },
  get admin() { return t("Only an administrator can do this."); },
  get other() { return t("Something went wrong. Try again."); },
});

/** A sentence the server sent (a refusal, a System Critics line), in the
 *  panel's language: by its template when it came with one (key, and args the
 *  values it put in: names and numbers, never translated; a number is written
 *  the language's way), else when it is one of the backend's whole sentences
 *  by its exact English (scripts/i18n_coverage.py server_sentences); anything
 *  else as it came. */
export function serverText(s, key, args) {
  const text = String(s == null ? "" : s);
  if (!I18N || !text || I18N.currentLanguage() === "en") return text;
  if (typeof key === "string" && key && I18N.t(key) !== key) {
    const vals = {};
    for (const [k, v] of Object.entries(args && typeof args === "object" ? args : {})) {
      vals[k] = typeof v === "number" ? v.toLocaleString(I18N.currentLanguage()) : v;
    }
    return I18N.t(key, vals);
  }
  const tr = I18N.t(text);
  return tr || text;
}
// Home Assistant's schema check (voluptuous) words its refusals for programmers.
const _SCHEMA = /@ data\[|required key not provided|extra keys not allowed|expected (a |an )?(str|int|float|bool|dict|list|number)|not a valid value|value must be (at|one)|length of value/i;
// Python's own words, should one ever reach a refusal.
const _PYTHON = /Traceback|NoneType|has no attribute|is not defined|object is not (subscriptable|iterable|callable)|unsupported operand|positional argument|keyword argument/;
const _BUG = new Set(["TypeError", "ReferenceError", "RangeError", "SyntaxError"]);

/** Whether a call failed with no answer from Home Assistant at all: the connection was lost (a restart, a dropped
 *  socket) or never there. The one rule for it (errorText's words, and the panel's read of the alerts, panel.js
 *  _loadAlertConfigs, which reads such a failure as "not read yet", not as a refusal). It is home-assistant-js-
 *  websocket's own error, whose codes are numbers (ERR_CONNECTION_LOST is 3); a server's refusal has a code that is a
 *  word. The library rejects a call cut off by a lost connection with a whole result message,
 *  {type: "result", success: false, error: {code: 3, message: "Connection lost"}} (lib/messages.ts error();
 *  Home Assistant's own frontend reads err.error?.code), and a number alone where no connection was made. Only
 *  those shapes: any other object with a number code (a browser's DOMException, a JSON body's {error: {code: 429}})
 *  is not the library's, so it is an error of its own, not a lost connection. Never throws. */
export function noAnswer(e) {
  try {
    return _libraryCode(e) !== null || _saysConnectionLost(e);
  } catch (_e) {
    return false;
  }
}

// home-assistant-js-websocket's ERR_CONNECTION_LOST (lib/errors.ts).
const ERR_CONNECTION_LOST = 3;

/** Whether a call was cut off by a lost connection (ERR_CONNECTION_LOST): it was sent, and Home Assistant went away
 *  before it answered, as a restart of Home Assistant does to the call that asked for it. Part of noAnswer, for the
 *  one caller that must tell it from a connection never made (c4local.js: the restart going ahead). Never throws. */
export function connectionLost(e) {
  try {
    return _libraryCode(e) === ERR_CONNECTION_LOST || _saysConnectionLost(e);
  } catch (_e) {
    return false;
  }
}

// The library's own error code (a number), or null: a number alone, a whole result message with a number code, or
// that message's error object passed on by a caller ({code: 3, ...}, a plain object: a browser's own errors are not).
function _libraryCode(e) {
  if (typeof e === "number") return e;
  if (!e || typeof e !== "object") return null;
  if (e.type !== "result") return Object.getPrototypeOf(e) === Object.prototype && e.code === ERR_CONNECTION_LOST ? e.code : null;
  return e.error && typeof e.error === "object" && typeof e.error.code === "number" ? e.error.code : null;
}

function _saysConnectionLost(e) {
  const msg = e && typeof e === "object" && typeof e.message === "string" ? e.message.trim() : "";
  return /^connection lost/i.test(msg);
}

/** The words to show for an error a call or the page threw. Never throws. */
export function errorText(e) {
  try {
    if (e == null) return ERROR_WORDS.other;
    if (typeof e === "string") return serverText(e.trim()) || ERROR_WORDS.other;
    if (noAnswer(e)) return ERROR_WORDS.connection;
    if (typeof e !== "object") return ERROR_WORDS.other;
    const code = e.code, msg = typeof e.message === "string" ? e.message.trim() : "";
    if (code === "unknown_command") return ERROR_WORDS.restart;
    if (code === "unknown_error" || _PYTHON.test(msg)) return ERROR_WORDS.server;
    if (_SCHEMA.test(msg)) return ERROR_WORDS.sent;
    if (msg === "Unauthorized") return ERROR_WORDS.admin;
    // fetch() that never reached anyone throws a TypeError of its own words: the network, not a bug.
    if (e.name === "TypeError" && /failed to fetch|networkerror|load failed|network request failed/i.test(msg)) return ERROR_WORDS.network;
    if (_BUG.has(String(e.name || ""))) return ERROR_WORDS.page;
    return serverText(msg, e.translation_key, e.translation_placeholders) || ERROR_WORDS.other;
  } catch (_e) {
    return ERROR_WORDS.other;
  }
}

/** A read that failed, as a view holds it until it is answered: the one rule for every read of a store PadSpan loads
 *  late (the alerts, panel.js _loadAlertConfigs; the device names, whos_where.js). The server says which state its
 *  store is in (ws_common.loaded_or_refuse); the page keeps no clock of its own.
 *    not read yet  no answer reached the page (noAnswer: a restart of Home Assistant, a dropped socket), not_ready
 *                  (the server is still loading the store), or unknown_command while PadSpan is not set up yet
 *                  (padspanSetUp: Home Assistant answers before PadSpan has registered its commands, in the first
 *                  seconds after a restart): {failed: null}, read again in 5 s.
 *    failing       the server answered and refused or failed: not_loaded (its start ended without the store: the log
 *                  says why), unknown_command once PadSpan is set up (this page and the PadSpan running don't
 *                  match: refresh the page, then restart Home Assistant; reading every 5 s would never end), or any
 *                  other error: {failed: {code, why, restart}}, why in the server's words
 *                  (errorText), read again every minute (and at every refresh, as the view reads). restart: true
 *                  for not_loaded, whose words say what to do (restart Home Assistant) and which reading again will
 *                  not bring this start: the view then promises no try again of its own.
 *  `hass`: the page's Home Assistant object (padspanSetUp reads it); without it, PadSpan's state is not known and an
 *  unknown_command is taken as not read yet.
 *  Returns {failed, againMs}. The view draws no form and offers no save from a failed read. Never throws. */
export function refusedRead(err, hass) {
  const code = String((err && typeof err === "object" && err.code) || "");
  if (noAnswer(err) || code === "not_ready" || (code === "unknown_command" && !padspanSetUp(hass))) {
    return { failed: null, againMs: 5000 };
  }
  return { failed: { code, why: errorText(err || {}), restart: code === "not_loaded" }, againMs: 60000 };
}

/** Whether Home Assistant has set PadSpan up: padspan_ha is in hass.config.components only once its setup is done,
 *  so a command it does not know before then is one it has not registered yet. False when that cannot be read.
 *  Never throws. */
export function padspanSetUp(hass) {
  try {
    const c = hass && hass.config && hass.config.components;
    return Array.isArray(c) && c.includes("padspan_ha");
  } catch (_e) {
    return false;
  }
}

// Shared by every copy of this module on the page. panel.js and
// lights_panel.js import it under different cache-buster queries, i.e. as
// two module instances; the throttle has to be one, or both panels count
// the same throw.
function _seen() {
  const g = globalThis;
  if (!g.__padspanUiErrorSeen || typeof g.__padspanUiErrorSeen !== "object") g.__padspanUiErrorSeen = {};
  return g.__padspanUiErrorSeen;
}

/**
 * Count one error event if it is PadSpan's: `ui_error:<module>`, and beside
 * it `ui_error_while:<openView>` — the tab that was on screen, which is not
 * always the module that threw (a helper, the panel shell). At most once per
 * module per minute: a throw inside a render loop fires as fast as the loop
 * does, and the signal worth having is "maps threw today". Never throws.
 * Returns the module name it counted, or null. `kind` names the kind instead
 * of the error's constructor (reportPatchError's "patch").
 */
export function reportUiError(ev, openView, send, now = Date.now(), kind = null) {
  try {
    const mod = uiErrorModule(ev);
    if (!mod) return null;
    const seen = _seen();
    if (now - (seen[mod] || 0) < THROTTLE_MS) return null;
    seen[mod] = now;
    send("ui_error:" + mod);
    const view = String(openView || "");
    if (_NAME.test(view)) send("ui_error_while:" + view);
    // Beside them (0.38.177), so a throw can be found in the code: its kind,
    // and the file and line it came from. Never the message.
    send("ui_error_kind:" + (kind || uiErrorKind(ev)));
    const at = uiErrorAt(ev);
    if (at && /^[a-z0-9_]{1,40}:[1-9][0-9]{0,4}$/.test(at)) send("ui_error_at:" + at);
    return mod;
  } catch (_e) {
    return null;   // the error reporter must never be the error
  }
}

/**
 * A live map's poll update that threw and was caught so the page went on
 * (panel.js _overviewPolled, Pure Live's map: the graphics review's G1):
 * its dots stood still for that poll and nothing on screen said so. Counted
 * as reportUiError counts a throw (the module, the tab, the line, once a
 * minute per module), with the kind "patch". Never throws.
 */
export function reportPatchError(err, openView, send, now = Date.now()) {
  return reportUiError({ type: "error", error: err }, openView, send, now, "patch");
}
