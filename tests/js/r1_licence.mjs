// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// RUN the panel's side of the buy-path plan's app step (R1, the owner's plan of 2026-12-05): the licence card's lines
// for a home the key doesn't count, the busy line on key entry, the buy links (the licence server's Buy link with this
// key's reference, never PayPal), and the trial offered once per home. The pytest wrapper is tests/test_r1_licence.py.
//
// usage: r1_licence.mjs <views-dir> [moments: a JSON list of ISO moments for the licence server's side]
// prints one JSON line: { out: {...}, failures: [...] }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { install, flush } from "./dom_shim.mjs";

const VIEWS = process.argv[2];
if (!VIEWS) { console.error("usage: r1_licence.mjs <views-dir>"); process.exit(2); }
install(globalThis);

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
const failures = [];
const out = {};
const S = await import(pathToFileURL(join(VIEWS, "settings.js")).href);
const ED = await import(pathToFileURL(join(VIEWS, "editions.js")).href);
const TO = await import(pathToFileURL(join(VIEWS, "trial_offer.js")).href);
const TE = await import(pathToFileURL(join(VIEWS, "trial_end.js")).href);
const run = (name, fn) => { try { fn(); } catch (e) { failures.push(`${name}: ${e && e.stack || e}`); } };

function ctxFor(settings, wsCall = async () => ({}), toasts = []) {
  return {
    hass: { user: { is_admin: true }, states: {} },
    state: { view: "settings", complexity: "advanced", _settingsTab: "features", model: { floors: [], areas: [] },
      settings: { telemetry_enabled: false, ...settings } },
    helpers: new Proxy({ el, esc: (s) => String(s), roomColor: () => "#52b788", helpBtn: noop, errorText: (e) => String(e) },
      { get: (t, k) => (k in t ? t[k] : noop) }),
    actions: new Proxy({ wsCall, renderRooms() {}, renderNav() {} }, { get: (t, k) => (k in t ? t[k] : () => {}) }),
    toast(m, isErr) { toasts.push({ m, isErr: !!isErr }); },
  };
}
function licenceCard(ctx) {
  const card = S.render(ctx)._all().find(n => (n.className || "") === "card" && /^PadSpan licence/.test((n.textContent || "").trim()));
  if (!card) throw new Error("no PadSpan licence card on Settings → Features");
  return card;
}
const statusOf = (s) => {
  const n = licenceCard(ctxFor(s))._all().find(x => /margin:8px 0 10px/.test(x.getAttribute && x.getAttribute("style") || ""));
  return n ? n.textContent : "";
};
// What a home the key doesn't count is told to do, under the card's first line: the words and the buttons there.
const reasonOf = (s) => {
  const n = licenceCard(ctxFor(s))._all().find(x => x.getAttribute && x.getAttribute("data-copy-home"));
  return n ? { text: n._all().filter(x => x.localName === "div").map(x => x.textContent).join(" | "),
               buttons: n._all().filter(x => x.localName === "button" || x.localName === "a").map(x => x.textContent.trim()) } : null;
};
const REF = "0123456789abcdef0123";
// A Pro key whose home the server doesn't count: refused at the daily check, so its date is now and the grace runs.
const COPY = { tier: "pro", pro_has_key: true, pro_active: true, license_tier: "pro", pro_days_left: -1,
               forensics_license_expires: "2026-12-05", license_home_status: "needs_report", license_pay_ref: REF };
// Past two homes with a report off on another home (needs_all_reports): this home's own report on, the key valid.
const ALL = { license_home_status: "needs_all_reports", telemetry_enabled: true,
              license_homes_warning: { warning: "reports_off", off_labels: ["Cabin", "Shop"] } };
const buttonsOf = (s) => licenceCard(ctxFor(s))._all().filter(n => n.localName === "button" || n.localName === "a").map(n => n.textContent.trim());
// The add-on offer's Buy links (settings.js addonOffer: data-addon), and the card's other buttons and links without them.
const isAddonLink = (n) => !!(n.getAttribute && n.getAttribute("data-addon"));
const addonsOf = (s) => licenceCard(ctxFor(s))._all().filter(isAddonLink).map(n => n.getAttribute("data-addon"));
const plainButtonsOf = (s) => licenceCard(ctxFor(s))._all().filter(n => (n.localName === "button" || n.localName === "a") && !isAddonLink(n))
  .map(n => n.textContent.trim());

run("copy", () => {
  out.copy = {
    needs_report: statusOf(COPY),
    activation_rate: statusOf({ ...COPY, license_home_status: "activation_rate" }),
    last_day: statusOf({ ...COPY, pro_days_left: -13 }),
    // The other refusals of a home (the key is valid there too): the same story, each with its own line under it.
    removed: statusOf({ ...COPY, license_home_status: "removed" }),
    limit: statusOf({ ...COPY, license_home_status: "activation_limit" }),
    frozen: statusOf({ ...COPY, license_home_status: "homes_frozen" }),
    reasons: Object.fromEntries(["activation_limit", "homes_frozen", "removed"].map(st => [st, reasonOf({ ...COPY, license_home_status: st })])),
    trial: statusOf({ ...COPY, license_is_trial: true }),
    addons: statusOf({ ...COPY, tier: "free", license_tier: "free", addon_key: true, license_addons: ["audio"],
                       addons_licensed: ["audio"], license_home_status: "activation_rate" }),
    lapsed: statusOf({ ...COPY, pro_active: false, pro_days_left: -20, license_home_status: "" }),   // a key that truly expired
    reason: reasonOf(COPY),
    reasonRate: reasonOf({ ...COPY, license_home_status: "activation_rate" }),
    allReports: statusOf({ ...COPY, ...ALL }),
    reasonAll: reasonOf({ ...COPY, ...ALL }),
    reasonAllOff: reasonOf({ ...COPY, ...ALL, telemetry_enabled: false }),
  };
  // After its 14 days (pro_active false): the owner's sentence in place of "expired" (2026-12-05), what to do under it,
  // and the buttons after it as they were; a home the key counts, another refusal, or a Bright Pro key: as before.
  // What the backend sends past the 14 days: the floor tier and no add-ons (ws_common effective_tier with the key
  // inactive; review of round 4).
  const OVER = { ...COPY, pro_active: false, pro_days_left: -20, tier: "free", addons_licensed: [] };
  // An add-on key on a home its key was refused: in the grace, and past it.
  const ADDON_KEY = { ...COPY, tier: "free", license_tier: "free", addon_key: true, license_addons: ["audio"], addons_licensed: ["audio"],
                      license_home_status: "activation_rate" };
  const ADDON_OVER = { ...ADDON_KEY, pro_active: false, pro_days_left: -20, addons_licensed: [] };
  const homesLines = (s) => licenceCard(ctxFor(s))._all()
    .filter(n => /color:#fbbf24;line-height:1.5;margin-bottom:8px/.test(n.getAttribute && n.getAttribute("style") || ""))
    .map(n => n.textContent);
  const forensicsLine = (s) => {
    const card = S.render(ctxFor(s))._all().find(n => (n.className || "") === "card" && /Enable presence-session recording/.test(n.textContent || ""));
    const n = card && card._all().find(x => /font-size:11px;margin-bottom:6px/.test(x.getAttribute && x.getAttribute("style") || ""));
    return n ? n.textContent : "";
  };
  const card = licenceCard(ctxFor(OVER));
  out.stopped = {
    needs_report: statusOf(OVER),
    activation_rate: statusOf({ ...OVER, license_home_status: "activation_rate" }),
    trial: statusOf({ ...OVER, license_is_trial: true }),
    removed: statusOf({ ...OVER, license_home_status: "removed" }),
    limit: statusOf({ ...OVER, license_home_status: "activation_limit" }),
    frozen: statusOf({ ...OVER, license_home_status: "homes_frozen" }),
    reasons: Object.fromEntries(["activation_limit", "homes_frozen", "removed"].map(st => [st, reasonOf({ ...OVER, license_home_status: st })])),
    buttonsOther: Object.fromEntries(["activation_limit", "homes_frozen", "removed"].map(st => [st, buttonsOf({ ...OVER, license_home_status: st })])),
    addonsOther: ["activation_limit", "homes_frozen", "removed"].flatMap(st => addonsOf({ ...OVER, license_home_status: st })),
    pitchOther: Object.fromEntries(["activation_limit", "homes_frozen", "removed"].map(st => [st, ED.proPitch({ ...OVER, license_home_status: st })])),
    forensicsOther: ["activation_limit", "homes_frozen", "removed"].map(st => forensicsLine({ ...OVER, license_home_status: st })),
    // An add-on key there: its own words (it is not Pro), the cause in the Homes part, and no list of add-ons to buy.
    addonKeyGrace: statusOf(ADDON_KEY),
    addonKey: statusOf(ADDON_OVER),
    addonKeyHomes: homesLines(ADDON_OVER),
    addonKeyOffer: addonsOf(ADDON_OVER),
    // Pro is offered to an add-on key only where buying it helps: never on a refused home, but for a key on all its
    // homes (Pro raises an add-on key's three homes to five).
    addonKeyButtons: Object.fromEntries(ED.HOME_STOPS.map(st => [st, buttonsOf({ ...ADDON_OVER, license_home_status: st })])),
    addonKeyGraceButtons: Object.fromEntries(ED.HOME_STOPS.map(st => [st, buttonsOf({ ...ADDON_KEY, license_home_status: st })])),
    addonKeyExpiredButtons: buttonsOf({ ...ADDON_OVER, license_home_status: "" }),
    addonKeyExpired: statusOf({ ...ADDON_OVER, license_home_status: "" }),
    addonKeyExpiredOffer: addonsOf({ ...ADDON_OVER, license_home_status: "" }),
    bright: statusOf({ ...OVER, license_tier: "bright" }),
    reason: reasonOf(OVER),
    reasonRate: reasonOf({ ...OVER, license_home_status: "activation_rate" }),
    // The other refusals' lines in the Homes part, each starting with its cause.
    homes: Object.fromEntries(["activation_limit", "homes_frozen", "removed", "needs_report"].map(st => [st,
      licenceCard(ctxFor({ ...OVER, license_home_status: st }))._all()
        .filter(n => /color:#fbbf24;line-height:1.5;margin-bottom:8px/.test(n.getAttribute && n.getAttribute("style") || ""))
        .map(n => n.textContent)])),
    buttons: plainButtonsOf(OVER),
    buttonsCounted: plainButtonsOf({ ...OVER, license_home_status: "" }),
    buttonsTrial: buttonsOf({ ...OVER, license_is_trial: true }),
    // The add-on offer: none where Pro stopped though the key is valid; a key that truly expired still gets it.
    addons: addonsOf(OVER),
    addonsRate: addonsOf({ ...OVER, license_home_status: "activation_rate" }),
    addonsAll: addonsOf({ ...OVER, ...ALL }),
    addonsLifetime: addonsOf({ ...OVER, forensics_license_expires: "2099-12-31" }),
    addonsTrial: addonsOf({ ...OVER, license_is_trial: true }),
    addonsCounted: addonsOf({ ...OVER, license_home_status: "" }),
    forensics: forensicsLine(OVER),
    forensicsExpired: forensicsLine({ ...OVER, license_home_status: "" }),
    forensicsBright: forensicsLine({ ...OVER, license_tier: "bright" }),
    pitch: ED.proPitch(OVER),
    pitchRate: ED.proPitch({ ...OVER, license_home_status: "activation_rate" }),
    pitchExpired: ED.proPitch({ ...OVER, license_home_status: "" }),
    pitchBright: ED.proPitch({ ...OVER, license_tier: "bright" }),
    allReports: statusOf({ ...OVER, ...ALL }),
    reasonAll: reasonOf({ ...OVER, ...ALL }),
    reasonAllOff: reasonOf({ ...OVER, ...ALL, telemetry_enabled: false }),
    buttonsAll: buttonsOf({ ...OVER, ...ALL }),
    buttonsRate: buttonsOf({ ...OVER, license_home_status: "activation_rate" }),
    buttonsLifetime: buttonsOf({ ...OVER, forensics_license_expires: "2099-12-31" }),
    homesAll: licenceCard(ctxFor({ ...OVER, ...ALL }))._all()
      .filter(n => /color:#fbbf24;line-height:1.5;margin-bottom:8px/.test(n.getAttribute && n.getAttribute("style") || ""))
      .map(n => n.textContent),
    forensicsAll: forensicsLine({ ...OVER, ...ALL }),
    pitchAll: ED.proPitch({ ...OVER, ...ALL }),
    pitchAllOff: ED.proPitch({ ...OVER, ...ALL, telemetry_enabled: false }),
  };
});

// The Overview's cards never sell to a home where the key is valid and only the home was refused (final review,
// 2026-12-06): a trial key there is not at its last day (the refusal wrote the key's date as now), and the half-off
// add-on card offers nothing the key doesn't already hold.
run("cards", () => {
  const now = Date.parse("2026-12-10T18:00:00Z");
  const trial = { license_is_trial: true, pro_has_key: true, pro_active: true, pro_ends_at: new Date(now - 3600e3).toISOString(),
                  pro_stops_at: new Date(now + 14 * 86400e3 - 3600e3).toISOString() };
  const sale = { tier: "free", pro_has_key: true, pro_active: false, addon_sale_card_done: false, addons_licensed: [] };
  // The "Pro for life ends Dec 15" card: a year's key in the refusal's grace, a key past it, and a trial key.
  const life = { pro_has_key: true, pro_active: true, pro_days_left: -1, lifetime_card_done: false };
  const each = (fn) => Object.fromEntries(["", ...ED.HOME_STOPS].map(st => [st || "counted", fn(st)]));
  out.cards = { stops: [...ED.HOME_STOPS],
                trialEnd: each(st => TE.trialEndPhase({ ...trial, license_home_status: st }, now)),
                sale: each(st => ED.addonSaleCardDue({ ...sale, license_home_status: st }, now)),
                life: each(st => [life, { ...life, pro_active: false }, { ...life, license_is_trial: true }]
                  .map(s => ED.lifetimeCardDue({ ...s, license_home_status: st }, now))) };
});

// "Turn on Help improve PadSpan" under the line: the place the report is turned on, never the report itself. Advanced:
// Settings → Tracking, the report's section open, scrolled to its card. Basic: just that card, with one way back.
run("report", () => {
  const sent = [];
  const open = (complexity) => {
    const ctx = ctxFor({ ...COPY, pro_active: false, pro_days_left: -20 }, async (type, data) => { sent.push([type, data]); return {}; });
    const btn = licenceCard(ctx)._all().find(n => n.localName === "button" && n.textContent.trim() === "Turn on Help improve PadSpan");
    if (!btn) throw new Error("no Turn on Help improve PadSpan button on the licence card");
    // The licence card is drawn in Advanced (Basic's Settings has no Features); the button's way there in each mode.
    ctx.state.complexity = complexity;
    btn.click();
    const st = ctx.state;
    const asked = { tab: st._settingsTab, view: st.view, reveal: st._presenceReveal || null, part: st._settingsPart || null,
                    focus: st._focus ? st._focus.part : null };
    const page = S.render(ctx);
    const card = page._all().find(n => n.getAttribute && n.getAttribute("data-focus-part") === "usage_report");
    const section = page._all().find(n => n.getAttribute && n.getAttribute("data-presence-section") === "privacy");
    return { ...asked, card: !!card, sectionOpen: section ? !!section.open : null,
             focusBar: !!page._all().find(n => n.getAttribute && n.getAttribute("data-focus-bar")),
             licence: !!page._all().find(n => (n.className || "") === "card" && /^PadSpan licence/.test((n.textContent || "").trim())) };
  };
  out.report = { advanced: open("advanced"), basic: open("basic"), sent };
});

// A refused activation: the panel's own line for a home the key doesn't count (the server's names "Settings → Presence"),
// the server's message for any other refusal.
run("refused", () => {
  const realPrompt = globalThis.prompt;
  globalThis.prompt = () => "PSPAN-AAAA-BBBB-CCCC-DDDD";
  out.refused = {};
  try {
    for (const status of ["needs_report", "needs_all_reports", "activation_rate", "removed", "activation_limit"]) {
      const toasts = [];
      const card = licenceCard(ctxFor({ tier: "free", pro_has_key: false }, async () => ({ ok: false, status,
        message: "Server words for " + status + " (Settings → Presence → Help improve PadSpan)." }), toasts));
      card._all().find(n => n.localName === "button" && /Enter licence key/.test(n.textContent)).click();
      out.refused[status] = toasts;
    }
  } finally { globalThis.prompt = realPrompt; }
});

run("busy", () => {
  const toasts = [];
  const sent = [];
  const realPrompt = globalThis.prompt;
  globalThis.prompt = () => "PSPAN-AAAA-BBBB-CCCC-DDDD";
  try {
    const card = licenceCard(ctxFor({ tier: "free", pro_has_key: false }, async (type, data) => {
      sent.push(type); return { ok: false, status: "busy" };
    }, toasts));
    const btn = card._all().find(n => n.localName === "button" && /Enter licence key/.test(n.textContent));
    btn.click();
  } finally { globalThis.prompt = realPrompt; }
  out.busy = { sent, toasts };
});

run("links", () => {
  const card = licenceCard(ctxFor({ tier: "free", pro_has_key: true, addon_key: true, pro_active: true, license_tier: "free",
    license_addons: ["audio"], addons_licensed: ["audio"], addons_running: ["audio"], pro_days_left: 700,
    forensics_license_expires: "2028-11-25", license_pay_ref: REF, addons_on_sale: ED.ADDONS.map(a => a.name) }));
  const hrefs = card._all().filter(n => n.localName === "a").map(a => a.getAttribute("href"));
  out.links = { hrefs, buyUrl: ED.buyUrl({ license_pay_ref: REF }), buyUrlNoKey: ED.buyUrl({}),
    buyLink: ED.buyLink({ license_pay_ref: REF }, ED.PRO_ITEMS.pass, "de"),
    refLinks: [ED.buyLink({ license_pay_ref: REF }, "padspan-addon-audio"), ED.buyUrl({ license_pay_ref: REF }),
               ED.buyLink({}, "padspan-addon-audio"), ED.BUY_URL, "https://www.paypal.com/?r=" + REF].map(ED.buyRefLink),
    pitch: ED.proPitch({ tier: "free", license_pay_ref: REF }).url };
});

run("trial", () => {
  const none = { tier: "free", pro_has_key: false };
  const addon = { tier: "free", pro_has_key: true, addon_key: true };
  out.trial = { none: TO.trialOfferable(none), noneHad: TO.trialOfferable({ ...none, trial_had: true }),
                addon: TO.trialOfferable(addon), addonHad: TO.trialOfferable({ ...addon, trial_had: true }) };
});

// The tiers wizard's first step ("What does each tier unlock?") names the trial "below" only where one is offered.
run("wizard", () => {
  const said = (s) => {
    const ctx = ctxFor(s);
    ctx.state._tiersWizard = { step: 1 };
    return /one-time 90-day free trial is available below/.test(S.render(ctx).textContent || "");
  };
  out.wizard = { none: said({ tier: "free", pro_has_key: false }), had: said({ tier: "free", pro_has_key: false, trial_had: true }),
                 addon: said({ tier: "free", pro_has_key: true, addon_key: true }),
                 addonHad: said({ tier: "free", pro_has_key: true, addon_key: true, trial_had: true }),
                 pro: said({ tier: "pro", pro_has_key: true, addon_key: false }) };
});

// A Bright install's tiers wizard on a day of the beta: Bright Pro and the $12 changeover are no longer sold (the owner,
// 2026-12-05), so its ladder and its buy step name PadSpan Pro.
run("bright", () => {
  const realNow = Date.now;
  const t = Date.parse("2026-12-10T12:00:00Z");
  Date.now = () => t;
  try {
    const s = { edition: "bright", tier: "free", pro_has_key: false, license_pay_ref: REF };
    const step = (n) => { const ctx = ctxFor(s); ctx.state._tiersWizard = { step: n }; return S.render(ctx); };
    const up = step(3);
    out.bright = { ladder: step(2).textContent, upgrade: up.textContent, buyUrl: ED.buyUrl(s), year: ED.proPrice(t),
      links: up._all().filter(n => n.localName === "a").map(a => ({ href: a.getAttribute("href"), text: a.textContent })) };
  } finally { Date.now = realNow; }
});

// The licence server's side (tests/fixtures/licence_server_13g.json, its price list tests/fixtures/catalogue.json): at
// each moment the test names (argv[3], ISO strings), the Buy links the licence card of a home without a key shows, and
// the prices the panel says then.
run("contract", () => {
  const moments = process.argv[3] ? JSON.parse(process.argv[3]) : [];
  const realNow = Date.now;
  out.contract = {};
  try {
    for (const iso of moments) {
      const t = Date.parse(iso);
      Date.now = () => t;
      const hrefs = licenceCard(ctxFor({ tier: "free", pro_has_key: false }))._all().filter(n => n.localName === "a")
        .map(a => a.getAttribute("href")).filter(h => String(h).startsWith(ED.BUY_LINK_URL));
      const addons = {};
      for (const a of ED.ADDONS) {
        const other = ED.ADDON_CROSS[a.name];
        addons[a.name] = { on_sale: ED.addonOnSale(a.name, t), specialty: a.category === "specialty",
          price: (ED.addonPriceParts(a.name, t) || {}).price || "",
          pair: other ? (ED.addonPriceFor({ tier: "free", addons_running: [other] }, a.name, t) || {}).price || "" : "" };
      }
      out.contract[iso] = { hrefs, year: ED.proPrice(t), lifetimeOpen: ED.proLifetimeOpen(t), pass: ED.PRO_PASS_PRICE,
        passOpen: ED.proPassOpen(t),
        lifetime: ED.boxingDayOpen(t) ? ED.PRO_LIFETIME_BOXING_PRICE : ED.proLifetimeStanding(t) ? ED.PRO_LIFETIME_PRICE
          : ED.proLifetimeLaunch(t) ? ED.PRO_LIFETIME_LAUNCH_PRICE : ED.PRO_LIFETIME_FULL_PRICE, addons };
    }
  } finally { Date.now = realNow; }
});

await flush();
// Written with a callback before exiting: CI cuts a node harness's output at 64 KiB otherwise.
process.stdout.write(JSON.stringify({ out, failures }) + String.fromCharCode(10), () => process.exit(failures.length ? 1 : 0));
