// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Boxing Day (the owner, 2026-12-03): Pro for life comes back for one day, December 26 in Pacific time, at its own
// price, told ahead from December 16. RUN, at each moment that matters, what the panel says about it outside the
// Overview card (tests/js/whats_new_card.mjs runs that one): editions.js's rules and words, the licence card
// (views/settings.js) for each kind of licence, the trial's end card's price line (views/trial_end.js) and the trial's
// price line (views/trial_offer.js trialLaunchLine); in English, German, French and Dutch. The clock is set here, never
// read. tests/test_boxing_day.py holds the words.
//
// usage: boxing_day.mjs <www-dir>
// prints one JSON line: { checks, failures, out }

import { readFileSync } from "node:fs";
import { pathToFileURL, fileURLToPath } from "node:url";
import { join } from "node:path";
import { install } from "./dom_shim.mjs";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: boxing_day.mjs <www-dir>"); process.exit(2); }
install(globalThis);

const checks = [], failures = [];
const check = (name, ok, detail) => { checks.push(name); if (!ok) failures.push({ name, detail: String(detail ?? "") }); };
const out = {};

function el(tag, attrs = {}, children = []) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v;
    else if (k === "id") n.id = v;
    else if (k === "style") n.setAttribute("style", v);
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null) n.setAttribute(k, String(v));
  }
  if (!Array.isArray(children)) children = [children];
  for (const c of children) {
    if (c === null || c === undefined) continue;
    if (typeof c === "string" || typeof c === "number") n.appendChild(document.createTextNode(String(c)));
    else n.appendChild(c);
  }
  return n;
}
const noop = () => el("span");

const ED = await import(pathToFileURL(join(WWW, "views", "editions.js")).href);
const S = await import(pathToFileURL(join(WWW, "views", "settings.js")).href);
const TE = await import(pathToFileURL(join(WWW, "views", "trial_end.js")).href);
const TO = await import(pathToFileURL(join(WWW, "views", "trial_offer.js")).href);
const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);

// The moments (Pacific time is UTC-8 in December).
const TIMES = {
  dec15_2359: Date.parse("2026-12-16T07:59:00Z"),
  dec16_0000: Date.parse("2026-12-16T08:00:00Z"),
  dec20: Date.parse("2026-12-20T20:00:00Z"),
  dec25_2359: Date.parse("2026-12-26T07:59:00Z"),
  dec26_0000: Date.parse("2026-12-26T08:00:00Z"),
  dec26_2359: Date.parse("2026-12-27T07:59:00Z"),
  dec27_0000: Date.parse("2026-12-27T08:00:00Z"),
  // Pro for life on sale again for good (the owner, 2026-12-31): editions.js's own moment, a minute before it, and two
  // months on. Read from editions.js, so the moment can move with the licence server's window.
  life_from_minus: Date.parse(ED.PRO_LIFETIME_FROM) - 60e3,
  life_from: Date.parse(ED.PRO_LIFETIME_FROM),
  life_later: Date.parse(ED.PRO_LIFETIME_FROM) + 60 * 86400e3,
};

// ── editions.js: the window, the ahead days and lifetime's words ────────────
out.rules = {};
for (const [name, now] of Object.entries(TIMES)) {
  out.rules[name] = { open: ED.boxingDayOpen(now), ahead: ED.boxingDayAhead(now), lifetime_open: ED.proLifetimeOpen(now),
    words: ED.proLifetimeWords(now), year: ED.proPrice(now) };
}
check("the window is editions.js's two moments", ED.boxingDayOpen(Date.parse(ED.BOXING_DAY_FROM))
  && !ED.boxingDayOpen(Date.parse(ED.BOXING_DAY_FROM) - 1) && ED.boxingDayOpen(Date.parse(ED.BOXING_DAY_UNTIL) - 1)
  && !ED.boxingDayOpen(Date.parse(ED.BOXING_DAY_UNTIL)));
check("told ahead from PRO_PASS_FROM until the window", !ED.boxingDayAhead(Date.parse(ED.PRO_PASS_FROM) - 1)
  && ED.boxingDayAhead(Date.parse(ED.PRO_PASS_FROM)) && !ED.boxingDayAhead(Date.parse(ED.BOXING_DAY_FROM)));
check("the card's words", ED.BOXING_DAY_CARD_TITLE === "Boxing Day: Pro for life $99"
  && ED.boxingDayCardText() === "Today only: PadSpan Pro for life, $99 CAD (about €64 / US$69), once. It ends at the end of December 26 (Pacific time). After that, Pro is $85 for two years or $49 a year. Keys already sold stay lifetime.",
  ED.BOXING_DAY_CARD_TITLE + " | " + ED.boxingDayCardText());

// Who the card is due to, at each moment: the Boxing Day card and the December 15 card.
const KIND = {
  nokey: { tier: "free", pro_has_key: false },
  trial: { tier: "pro", pro_has_key: true, pro_active: true, license_is_trial: true, pro_days_left: 40 },
  lapsed: { tier: "free", pro_has_key: true, pro_active: false, pro_days_left: -30 },
  annual: { tier: "pro", pro_has_key: true, pro_active: true, pro_days_left: 200 },
  pass: { tier: "pro", pro_has_key: true, pro_active: true, pro_days_left: 700 },
  lifetime: { tier: "pro", pro_has_key: true, pro_active: true, pro_days_left: 26000 },
  bright_year: { tier: "bright", pro_has_key: true, pro_active: true, pro_days_left: 200 },
  not_loaded: { tier: "free" },
  refused_home: { tier: "free", pro_has_key: true, pro_active: false, license_home_status: "needs_report" },   // the key is valid
};
const FLAGS = { boxing_day_card_done: false, lifetime_card_done: false };
out.due = {};
for (const [name, now] of Object.entries(TIMES)) {
  out.due[name] = {};
  for (const [kind, s] of Object.entries(KIND)) {
    out.due[name][kind] = { boxing: ED.boxingDayCardDue({ ...FLAGS, ...s }, now), lifetime: ED.lifetimeCardDue({ ...FLAGS, ...s }, now) };
  }
  // Seen already (most houses have lifetime_card_done): only the Boxing Day card's own flag counts.
  out.due[name].nokey_saw_dec15 = { boxing: ED.boxingDayCardDue({ ...KIND.nokey, boxing_day_card_done: false, lifetime_card_done: true }, now) };
  out.due[name].nokey_done = { boxing: ED.boxingDayCardDue({ ...KIND.nokey, boxing_day_card_done: true, lifetime_card_done: true }, now) };
  out.due[name].nokey_older_backend = { boxing: ED.boxingDayCardDue({ ...KIND.nokey, lifetime_card_done: true }, now) };
}

// ── The licence card (Settings → Features → PadSpan licence) ────────────────
const LKIND = {
  nokey: { tier: "free", pro_has_key: false },
  trial: { tier: "pro", pro_has_key: true, pro_active: true, license_is_trial: true, license_tier: "pro", pro_days_left: 40,
           forensics_license_expires: "2027-01-30" },
  lapsed: { tier: "free", pro_has_key: true, pro_active: false, license_tier: "pro", forensics_license_expires: "2026-09-01" },
  annual: { tier: "pro", pro_has_key: true, pro_active: true, license_tier: "pro", pro_days_left: 300, forensics_license_expires: "2027-10-20" },
  lifetime: { tier: "pro", pro_has_key: true, pro_active: true, license_tier: "pro", pro_days_left: 26000, forensics_license_expires: "2099-12-31" },
  // An add-on key: offered Pro as a free install is (paid with its email, the key becomes Pro).
  addons: { tier: "free", pro_has_key: true, addon_key: true, pro_active: true, license_tier: "free", license_addons: ["audio"],
            license_addons_until: { audio: "2028-11-25 10:00:00" }, addons_licensed: ["audio"], pro_days_left: 700,
            forensics_license_expires: "2028-11-25" },
};
function licenceCard(settings) {
  const ctx = {
    hass: { user: { is_admin: true }, states: {} },
    state: { view: "settings", complexity: "advanced", _settingsTab: "features", model: { floors: [], areas: [] },
      settings: { ...settings, telemetry_enabled: false } },
    helpers: new Proxy({ el, esc: (s) => String(s), roomColor: () => "#52b788", helpBtn: noop },
      { get: (t, k) => (k in t ? t[k] : noop) }),
    actions: new Proxy({ wsCall: async () => ({}), renderRooms() {}, renderNav() {} },
      { get: (t, k) => (k in t ? t[k] : () => {}) }),
    toast() {},
  };
  const card = S.render(ctx)._all().find(n => (n.className || "") === "card" && /^(PadSpan licence|PadSpan-Lizenz|Licence PadSpan|PadSpan-licentie)/.test((n.textContent || "").trim()));
  if (!card) throw new Error("no PadSpan licence card on Settings → Features");
  const all = card._all();
  const life = all.find(n => n.localName === "a" && /for life|two years for|auf Lebenszeit|zwei Jahre für|à vie|deux ans pour|voor het leven|twee jaar voor/.test(n.textContent));
  const ahead = all.find(n => n.getAttribute && n.getAttribute("data-boxing-day") === "ahead");
  // On Boxing Day: lifetime's line of its own, below the pass's (a Buy link like it).
  const today = all.find(n => n.getAttribute && n.getAttribute("data-boxing-day") === "today");
  const todayA = today ? today._all().find(n => n.localName === "a") : null;
  // From PRO_LIFETIME_FROM: lifetime's line of its own, below the pass's, for good.
  const standing = all.find(n => n.getAttribute && n.getAttribute("data-pro-life") === "standing");
  const standingA = standing ? standing._all().find(n => n.localName === "a") : null;
  // The buy button: the year's price.
  const buy = all.find(n => n.localName === "a" && /\$4[59] CAD/.test(n.textContent));
  return { life: life ? life.textContent : null, href: life ? life.getAttribute("href") : null, target: life ? life.getAttribute("target") : null,
    ahead: ahead ? ahead.textContent : null, buy: buy ? buy.textContent : null,
    today: today ? today.textContent : null, today_href: todayA ? todayA.getAttribute("href") : null,
    today_target: todayA ? todayA.getAttribute("target") : null,
    standing: standing ? standing.textContent : null, standing_href: standingA ? standingA.getAttribute("href") : null,
    standing_target: standingA ? standingA.getAttribute("target") : null };
}
// The paywall's buy line (views/trial_offer.js trialOfferCard, a house with no key): English in every language.
function paywallLine() {
  const card = TO.trialOfferCard({ el, settings: { tier: "free", pro_has_key: false, telemetry_enabled: true }, isAdmin: true,
    callWS: async () => null, telemetry() {}, toast() {}, rerender() {}, onStarted() {} }, "atlas");
  const n = card && (card.querySelector("[data-trial=buy]") || card.querySelector("[data-trial=buy-text]"));
  return n ? n.textContent : null;
}

const realFetch = globalThis.fetch;
globalThis.fetch = async (u) => {
  try { return { ok: true, json: async () => JSON.parse(readFileSync(fileURLToPath(String(u).split("?")[0]), "utf8")) }; }
  catch (_) { return { ok: false }; }
};
const panelSrc = readFileSync(join(WWW, "panel.js"), "utf8");
const GROUPS = JSON.parse(/_loadPanelLanguage\(\)\{[\s\S]*?useLanguage\(this\._hass, (\[[^\]]*\])\)/.exec(panelSrc)[1]);

const realNow = Date.now;
out.licence = {}; out.trial_end = {}; out.trial_line = {}; out.paywall = {};
for (const lang of ["en", "de", "fr", "nl"]) {
  const got = await I.useLanguage({ locale: { language: lang } }, GROUPS);
  check(`${lang} loads`, got === lang, got);
  out.licence[lang] = {}; out.trial_end[lang] = {}; out.paywall[lang] = {};
  for (const [name, now] of Object.entries(TIMES)) {
    Date.now = () => now;
    try {
      out.licence[lang][name] = {};
      for (const [kind, s] of Object.entries(LKIND)) {
        try { out.licence[lang][name][kind] = licenceCard(s); }
        catch (e) { failures.push({ name: `licence ${lang} ${name} ${kind}`, detail: String(e && e.message || e) }); }
      }
      out.trial_end[lang][name] = TE.priceText(now);
      out.paywall[lang][name] = paywallLine();
      if (lang === "en") out.trial_line[name] = TO.trialLaunchLine(now);
    } finally { Date.now = realNow; }
  }
}
await I.useLanguage({ locale: { language: "en" } }, GROUPS);
globalThis.fetch = realFetch;

// Each line buys one item: the licence server's Buy link (editions.js buyLink), which charges that moment's price.
const item = (i) => ED.buyLink({}, i, "en");
check("the licence card's line buys lifetime until December 15, then the two-year pass, Boxing Day too, in a new tab",
  Object.entries(out.licence.en).every(([t, day]) => ["nokey", "trial", "lapsed"].every(k => day[k].target === "_blank"
    && day[k].href === item(t === "dec15_2359" ? ED.PRO_ITEMS.lifetime : ED.PRO_ITEMS.pass))));
check("a running paid key's card has no lifetime line and no ahead line",
  Object.values(out.licence).every(l => Object.values(l).every(day => ["annual", "lifetime"].every(k => day[k] && day[k].life === null
    && day[k].ahead === null && day[k].today === null && day[k].standing === null))));
check("from PRO_LIFETIME_FROM, lifetime's own line buys lifetime in a new tab, for no key, a trial, a lapsed key and an add-on key",
  ["life_from", "life_later"].every(t => ["nokey", "trial", "lapsed", "addons"].every(k => out.licence.en[t][k].standing_href === item(ED.PRO_ITEMS.lifetime)
    && out.licence.en[t][k].standing_target === "_blank"))
  && Object.entries(out.licence.en).every(([t, day]) => ["life_from", "life_later"].includes(t) || ["nokey", "trial", "lapsed", "addons"].every(k => day[k].standing === null)));
check("lifetime's own line is for this key, and German in a German panel", (() => {
  const real = Date.now, r = "0123456789abcdef0123"; Date.now = () => TIMES.life_from;
  try { return licenceCard({ ...LKIND.trial, license_pay_ref: r }).standing_href === ED.buyLink({ license_pay_ref: r }, ED.PRO_ITEMS.lifetime, "en"); }
  finally { Date.now = real; }
})() && out.licence.de.life_from.nokey.standing_href === ED.buyLink({}, ED.PRO_ITEMS.lifetime, "de")
  && out.licence.de.life_from.nokey.standing_href.includes("lang=de") && out.licence.de.life_from.nokey.standing_href.includes("from=app"));
check("Boxing Day's lifetime line buys lifetime in a new tab",
  ["dec26_0000", "dec26_2359"].every(t => ["nokey", "trial", "lapsed"].every(k => out.licence.en[t][k].today_href === item(ED.PRO_ITEMS.lifetime)
    && out.licence.en[t][k].today_target === "_blank")));
check("Boxing Day's lifetime line is for this key, and German in a German panel", (() => {
  const real = Date.now, r = "0123456789abcdef0123"; Date.now = () => TIMES.dec26_0000;
  try { return licenceCard({ ...LKIND.trial, license_pay_ref: r }).today_href === ED.buyLink({ license_pay_ref: r }, ED.PRO_ITEMS.lifetime, "en"); }
  finally { Date.now = real; }
})() && out.licence.de.dec26_0000.nokey.today_href === ED.buyLink({}, ED.PRO_ITEMS.lifetime, "de"));

process.stdout.write(JSON.stringify({ checks, failures, out }) + "\n", () => process.exit(failures.length ? 1 : 0));
