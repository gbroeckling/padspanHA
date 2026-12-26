// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The Overview's "Enhanced security is on: keep it?" card (panel.js _securityAskCard), run for real: the
// method lifted out of panel.js and called on a stand-in panel under the DOM shim. Who sees it, what it says (that
// nothing is hidden in the entities until it is answered, and what Keep it on does to them), what
// each of its two buttons saves and says, that an answer ends it, and that a save refused keeps it.
//
// usage: security_ask.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...] }

import { readFileSync } from "node:fs";
import { join } from "node:path";
import * as shim from "./dom_shim.mjs";
import { panelT } from "./panel_t.mjs";

const WWW = process.argv[2];
shim.install(globalThis);
// Line endings as checked out (CRLF on a Windows checkout, LF here): one form to cut by.
const src = readFileSync(join(WWW, "panel.js"), "utf-8").replace(/\r\n/g, "\n");
const start = src.indexOf("  _securityAskCard(compact){");
const end = src.indexOf("\n  _telemetryAskCard(compact){", start);
const elAt = src.indexOf("function el(tag, attrs={}, children=[]){");
const elSrc = src.slice(elAt, src.indexOf("\n}\n", elAt) + 2);
const method = src.slice(start, end).trim().replace(/^_securityAskCard\(compact\)\{/, "").replace(/\}\s*$/, "");

const failures = [];
const cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };
const tick = () => shim.flush();
// t(): panel.js's own, the English.
const { t } = panelT(src);
const make = new Function("t", elSrc + "\nreturn function(compact){" + method + "};");

function panel({ admin = true, kiosk = false, ask = "due", on = true, fail = false } = {}){
  const calls = [], toasts = [];
  const p = {
    state: { settings: { enhanced_security_ask: ask, enhanced_security: on }, kioskMode: kiosk },
    _hass: { user: { is_admin: admin } },
    // As ws_settings answers it: the answer kept, the switch off for "off".
    _callWS: async (msg) => {
      calls.push(msg);
      if (fail) throw new Error("refused");
      const settings = { ...p.state.settings, enhanced_security_ask: msg.enhanced_security_ask };
      if (msg.enhanced_security_ask === "off") settings.enhanced_security = false;
      return { settings };
    },
    _toast: (text, bad) => toasts.push([text, !!bad]),
    _scheduleRender: () => { p.renders += 1; },
    renders: 0, calls, toasts,
  };
  p.card = make(t).bind(p);
  return p;
}
const button = (card, word) => card.querySelector(`button[data-security-ask="${word}"]`);

// An administrator in a home whose question is due: the card, on the Overview and in the compact bar.
for (const compact of [false, true]) {
  const p = panel();
  const card = p.card(compact);
  const keep = card && button(card, "kept"), off = card && button(card, "off");
  check(`shown: ${compact ? "compact" : "full"}: its title, what it asks, Keep it on and Turn it off`,
    card && card.getAttribute("data-security-ask") === "1"
    && /^Enhanced security is on: keep it\?/.test(card.textContent)
    && /PadSpan 0\.38\.270 to 0\.38\.367 turned it on at setup/.test(card.textContent)
    && /in PadSpan everyone else sees where people and things are, without signal strengths/.test(card.textContent)
    && /Your entities stay as they are until you answer\./.test(card.textContent)
    && /Keep it on, and PadSpan's entities also drop addresses, IDs and signal readings/.test(card.textContent)
    && /each receiver's distance sensor becomes unavailable/.test(card.textContent)
    && /automations or dashboards that use them stop working until it is turned off\./.test(card.textContent)
    && keep && keep.textContent === "Keep it on" && off && off.textContent === "Turn it off"
    && /border-top/.test(card.getAttribute("style")) === compact && p.calls.length === 0,
    { text: card && card.textContent, style: card && card.getAttribute("style") });
}
// Who never sees it.
{
  const out = {};
  for (const [k, o] of [["not an administrator", { admin: false }], ["a wall screen", { kiosk: true }],
                        ["kept already", { ask: "kept" }], ["turned off already", { ask: "off" }],
                        ["never asked", { ask: "" }], ["the switch off", { on: false }]]) {
    const p = panel(o);
    out[k] = [p.card(false), p.card(true), p.calls.length];
  }
  check("hidden: never for a non-administrator, a wall screen, a question not due, or with the switch off",
    Object.values(out).every(([a, b, n]) => a === null && b === null && n === 0),
    Object.fromEntries(Object.entries(out).map(([k, v]) => [k, [!!v[0], !!v[1], v[2]]])));
}
// Keep it on.
{
  const p = panel();
  button(p.card(false), "kept").click(); await tick(); await tick();
  check("keep: saves kept, says it stays on, and the card is gone",
    JSON.stringify(p.calls) === JSON.stringify([{ type: "padspan_ha/settings_set", enhanced_security_ask: "kept" }])
    && JSON.stringify(p.toasts) === JSON.stringify([["Enhanced security stays on.", false]])
    && p.state.settings.enhanced_security === true && p.renders === 1 && p.card(false) === null && p.card(true) === null,
    { calls: p.calls, toasts: p.toasts, settings: p.state.settings, renders: p.renders });
}
// Turn it off.
{
  const p = panel();
  button(p.card(true), "off").click(); await tick(); await tick();
  check("off: saves off, says where to turn it on again, and the card is gone",
    JSON.stringify(p.calls) === JSON.stringify([{ type: "padspan_ha/settings_set", enhanced_security_ask: "off" }])
    && JSON.stringify(p.toasts) === JSON.stringify([["Enhanced security is off. Settings → Tracking turns it on again.", false]])
    && p.state.settings.enhanced_security === false && p.renders === 1 && p.card(false) === null,
    { calls: p.calls, toasts: p.toasts, settings: p.state.settings });
}
// A save refused.
{
  const p = panel({ fail: true });
  button(p.card(false), "off").click(); await tick(); await tick();
  check("refused: says the setting was not saved, and the card stays",
    JSON.stringify(p.toasts) === JSON.stringify([["Failed to save setting", true]]) && p.renders === 1
    && p.card(false) !== null && p.state.settings.enhanced_security_ask === "due",
    { toasts: p.toasts, settings: p.state.settings });
}

process.stdout.write(JSON.stringify({ cases, failures }) + "\n", () => process.exit(0));   // exit only once the result is written (a pipe holds 64 KiB)
