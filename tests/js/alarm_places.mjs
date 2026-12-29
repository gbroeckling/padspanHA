// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The owner's three choices about where alarms go (2026-12-27), as the pages show them (views/alert_recipients.js):
// Settings' "Where alarms go" while PadSpan's alerts failed to load, its Save now while the house waits, and the
// alert forms' Remove beside "Alarms go to ... through this alert" (Follow, Basic and Advanced, and Manage). RUN: drawn with a fake Home Assistant, as
// tests/js/follow_address.mjs draws its forms.
//
// usage: alarm_places.mjs <www/padspan-ha dir>; prints one JSON line.
//        alarm_places.mjs <www/padspan-ha dir> --table <file>: the file is {case: {cfg: an alert as follow_alert_get
//        answers it, services: notify_services_list's answer, admin (default true), enhanced (Enhanced security on)}};
//        prints {case: {form: the lines of its places, "form:controls": the controls it draws that can be used,
//        "form:text": all the form's text}}, each case drawn in Follow (Basic, Advanced) and Manage.

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

install(globalThis);
const view = (name) => import(pathToFileURL(join(process.argv[2], "views", name)).href);
const REC = await view("alert_recipients.js"), FOLLOW = await view("follow.js"), MANAGE = await view("manage.js");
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

const ME = "jordan@example.com";
const SERVICES = { services: ["notify.mobile_app_pixel", "notify.pushover", "notify.smtp_home"], suggested: "notify.pushover",
  waiting: [], mail_targets: ["notify.smtp_home"] };
const lines = (box) => box._all().filter(n => n.localName === "div" && !n._all().some(x => x.localName === "div" || x.localName === "select"))
  .map(n => n.textContent).filter(Boolean);
const buttons = (box) => box._all().filter(n => n.localName === "button").map(n => n.textContent);

// Settings' "Where alarms go" drawn from what came with the settings; `after`: the notices the server gives when asked
// again (a change made while the alerts failed to load is read back from the server).
async function settings(notices, { admin = true, after = null } = {}) {
  const saves = [], asked = [];
  const ctx = { state: {}, isAdmin: admin, errorText: (e) => e.message,
    ws: async (m) => { asked.push(m); return { ...SERVICES, notices: after || notices }; } };
  let box = REC.noticePlaces(el, ctx, { _notices: notices }, async (patch) => { saves.push(patch); return {}; });
  await wait();
  const drawn = { lines: lines(box), buttons: buttons(box), asked: asked.length };
  const click = async (word) => { box._all().find(n => n.localName === "button" && n.textContent === word)?.click(); await wait(); };
  await click("Remove");
  return { ...drawn, saved: saves, askedAfter: asked.map(m => m.type), after: lines(box) };
}

const out = {};
const FAILED = { follow: null, failed: true, waiting: [["loading", ""]], labels: { "notify.mobile_app_pixel": "Pixel 7" } };
out.failed = {
  places: await settings({ ...FAILED, fallback: [["notify.pushover", ""]], added: [["notify.mobile_app_pixel", ""], ["", ME]],
                           backup: [["notify.pushover", ""], ["notify.mobile_app_pixel", ""], ["", ME]] },
                         { after: { ...FAILED, fallback: [], added: [["notify.mobile_app_pixel", ""], ["", ME]],
                                    backup: [["notify.mobile_app_pixel", ""], ["", ME]] } }),
  none: await settings({ ...FAILED, fallback: [], added: [], backup: [] }),
  notSaved: await settings({ ...FAILED, fallback: null, added: [["notify.pushover", ""]], backup: [["notify.pushover", ""]] }),
  // The server could not say (the settings not loaded either): still being read, as before.
  unknown: await settings({ ...FAILED, fallback: null, added: [], backup: null }),
  member: await settings({ ...FAILED, fallback: [], added: [], backup: [] }, { admin: false }),
};
// Save now while the house waits: the first press asks what would be saved and shows it by name; the second sends back
// what was shown. answers: what the server gives to each ask, in turn.
async function saveNow(notices, answers, { admin = true } = {}) {
  const asked = [];
  const ctx = { state: {}, isAdmin: admin, errorText: (e) => e.message,
    ws: async (m) => { asked.push(m); if (m.type !== "padspan_ha/alert_places_save_now") return { ...SERVICES, notices };
                       const a = answers.shift(); if (a instanceof Error) throw a; return a; } };
  const box = REC.noticePlaces(el, ctx, { _notices: notices }, async () => ({}));
  await wait();
  const steps = [{ lines: lines(box), buttons: buttons(box) }];
  for (const word of ["Save now", "Save these places", "Save these places"]) {
    const b = box._all().find(n => n.localName === "button" && n.textContent === word);
    if (!b) break;
    b.click();
    await wait();
    steps.push({ pressed: word, lines: lines(box), buttons: buttons(box),
                 status: box._all().filter(n => n.localName === "span").map(n => n.textContent).join("") });
  }
  return { steps, asked: asked.filter(m => m.type === "padspan_ha/alert_places_save_now") };
}
const WAITING = { follow: [], fallback: null, added: [], failed: false, can_save_now: true,
                  waiting: [["integration", "Google Mail"]], labels: { "notify.mobile_app_pixel": "Pixel 7" } };
const PREVIEW = { alarms: [["notify.smtp_home", ""], ["", ME]], fallback: [["notify.smtp_home", ""]],
                  alerts: [{ name: "Keys", places: [["", ME]], alarms: [["notify.smtp_home", ""]], unused: "" },
                           { name: "Wallet", places: [], alarms: [], unused: "sam@example.com" }],
                  waiting: [["integration", "Google Mail"]], labels: { "notify.mobile_app_pixel": "Pixel 7" }, seen: "abc" };
const SAVED = { follow: [["", ME]], fallback: [["notify.smtp_home", ""]], added: [], failed: false, can_save_now: false, waiting: [] };
out.saveNow = {
  saved: await saveNow(WAITING, [{ saved: false, preview: PREVIEW }, { saved: true, notices: SAVED }]),
  changed: await saveNow(WAITING, [{ saved: false, preview: PREVIEW },
                                   { saved: false, changed: true, preview: { ...PREVIEW, alarms: [], fallback: [], seen: "def",
                                     alerts: [{ name: "Keys", places: [], alarms: [] }] } },
                                   { saved: true, notices: SAVED }]),
  refused: await saveNow(WAITING, [new Error("PadSpan hasn't finished loading.")]),
  notOffered: await saveNow({ ...WAITING, can_save_now: false }, []),
  saved_house: await saveNow({ ...SAVED }, []),
  member: await saveNow(WAITING, [], { admin: false }),
};
// An alert form (Follow or Manage) with Remove beside its alarms line: pressed, then "Yes, remove". answers: what the
// server gives each ask of padspan_ha/follow_alert_alarms_remove, in turn.
const any = () => new Proxy(() => el("span"), { get: (_t, k) => (k === "then" ? undefined : any()) });
const orAny = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : any()) });
const ALARMS_ONLY = { email: ME, recipients: [], recipients_of: ["", ME], picked_at_update: [],
                      notice_places: [["notify.smtp_home", ""], ["", ME]] };
async function alertForm(which, cfg, answers, { admin = true, enhanced = false, services = SERVICES } = {}) {
  const asked = [];
  const key = which === "manage" ? "AA:00" : "ble:x";
  const tag = { key: "ble:x", address: "AA:00", user_label: "Keys", room: "Hall", kind: "ble" };
  const state = { dataMode: "live", complexity: which === "follow-basic" ? "basic" : "advanced", followedAddrs: new Set(),
    settings: { enhanced_security: enhanced }, model: { areas: [], floors: [] },
    live: { snapshot: { objects: { list: [tag] }, ble: { radios: [], advertisements: [] } } },
    followAddr: "ble:x", manageTab: "events", _objectLabelsLoaded: true, followAlertConfig: { [key]: { ...cfg } } };
  let root;
  const draw = () => { root = (which === "manage" ? MANAGE : FOLLOW).render(ctx); };
  const wsCall = async (cmd, d) => {
    if (cmd === "padspan_ha/notify_services_list") return services;
    if (cmd !== "padspan_ha/follow_alert_alarms_remove") return {};
    asked.push(d);
    return answers.shift();
  };
  const ctx = orAny({ state, toast() {}, hass: { states: {}, user: { is_admin: admin } },
    helpers: orAny({ el, esc: String, radioShortId: () => "", helpBtn: () => el("button"), errorText: (e) => e.message }),
    actions: orAny({ wsCall, followAlertSave: async () => ({ ok: true }), renderRooms: draw, objectLabelList: async () => ({}),
                     followAlertGet: async () => ({}) }) });
  draw();
  await wait();
  const share = () => root._all().find(n => n.getAttribute && n.getAttribute("data-alarm-share") !== null);
  const linesOf = (n) => (n ? n._all().filter(x => x.localName === "div" && !x._all().some(y => y.localName === "div")).map(x => x.textContent) : []);
  const press = async (word) => { share()?._all().find(n => n.localName === "button" && n.textContent === word)?.click(); await wait(); };
  const text = () => root.textContent;
  const removeButton = () => !!share()?._all().some(n => n.localName === "button" && n.textContent === "Remove");
  const rec = () => root._all().find(n => n.getAttribute && n.getAttribute("data-recipients") !== null);
  // The controls a person can use: in the places (a row's select, address and Remove, Add another place, Use), the
  // form's Save, Delete and Test, and the ticks not disabled.
  const usable = (n) => ["button", "select", "input"].includes(n.localName) && !n.disabled;
  const controls = () => ({ places: rec()._all().filter(usable).map((n) => n.localName === "button" ? n.textContent : n.localName),
                            save: root._all().filter((n) => usable(n) && n.localName === "button" && /^Save/.test(n.textContent)).length,
                            remove: root._all().filter((n) => usable(n) && n.localName === "button" && n.textContent === "Delete").length,
                            test: root._all().filter((n) => usable(n) && n.localName === "button" && /Test/.test(n.textContent)).length,
                            ticks: root._all().filter((n) => usable(n) && n.getAttribute && n.getAttribute("type") === "checkbox").length });
  const steps = [{ remove: !!share(), removeButton: removeButton(), lines: linesOf(share()), controls: controls(), text: text(),
                   alarmsLine: text().includes("through this alert."),
                   // The lines under the places' rows (a row, its select and its Remove, is not a line).
                   recLines: rec()._all().filter(x => x.localName === "div" && !x._all().some(y => y.localName === "div" || y.localName === "select"))
                     .map(x => x.textContent) }];
  await press("Remove");
  steps.push({ lines: linesOf(share()) });
  await press("Yes, remove");
  steps.push({ lines: linesOf(share()), remove: !!share(), alarmsLine: text().includes("through this alert."),
               saved: /Saved/.test(text()) });
  return { steps, asked };
}
const FORMS = ["follow-basic", "follow-advanced", "manage"];
if (process.argv[3] === "--table") {
  const got = {};
  for (const [name, c] of Object.entries(JSON.parse(readFileSync(process.argv[4], "utf-8")))) {
    got[name] = {};
    for (const which of FORMS) {
      const first = (await alertForm(which, c.cfg, [], { services: c.services, admin: c.admin !== false,
                                                         enhanced: c.enhanced === true })).steps[0];
      got[name][which] = first.recLines;
      got[name][`${which}:controls`] = first.controls;
      got[name][`${which}:text`] = first.text;
    }
  }
  await new Promise((r) => process.stdout.write(JSON.stringify(got) + "\n", r));
  process.exit(0);
}
const NONE = { gone: [], still_kept: [], still_other: [], new_kept: [], new_other: [] };
const SHARE = { ...NONE, stops: [["notify.smtp_home", ""], ["", ME]], after: [["notify.mobile_app_pixel", ""]],
                gone: [["notify.smtp_home", ""], ["", ME]] };
// A sixth alert's phone let in, the kept place still told: what alert_recipients.py alarm_share gives then.
const NEWLY = { ...NONE, stops: SHARE.stops, after: [["notify.smtp_home", ""], ["notify.p4", ""]], gone: [["", ME]],
                still_kept: [["notify.smtp_home", ""]], new_other: [["notify.p4", ""]] };
const MEMBER = { stops: SHARE.stops, after: null, gone: null, still_kept: null, still_other: null, new_kept: null, new_other: null,
                 after_someone: true };
const AFTER = { ...ALARMS_ONLY, notice_places: [] };
out.remove = {};
for (const which of FORMS) {
  out.remove[which] = {
    removed: await alertForm(which, ALARMS_ONLY, [{ share: SHARE }, { removed: true, share: null, changed: false, config: AFTER }]),
    nobody: await alertForm(which, ALARMS_ONLY, [{ share: { ...SHARE, after: [] } }, { removed: false, changed: true, share: { ...SHARE, after: [] } }]),
    newly: await alertForm(which, ALARMS_ONLY, [{ share: NEWLY }]),
    member: await alertForm(which, ALARMS_ONLY, [{ share: MEMBER }], { admin: false }),
    memberAdds: await alertForm(which, ALARMS_ONLY, [{ share: { ...MEMBER, adds_someone: true } }], { admin: false }),
    enhancedMember: await alertForm(which, ALARMS_ONLY, [], { admin: false, enhanced: true }),
    waiting: await alertForm(which, { on_arrive: true, email: ME, _places_state: "waiting",
                                      _places_now: { alert: [["", ME]], alarms: [["", ME], ["notify.smtp_home", ""]] } }, []),
    notRead: await alertForm(which, { ...ALARMS_ONLY, _alarms_read: false }, []),
  };
}
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
