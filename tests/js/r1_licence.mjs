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
const run = (name, fn) => { try { fn(); } catch (e) { failures.push(`${name}: ${e && e.stack || e}`); } };

function ctxFor(settings, wsCall = async () => ({}), toasts = []) {
  return {
    hass: { user: { is_admin: true }, states: {} },
    state: { view: "settings", complexity: "advanced", _settingsTab: "features", model: { floors: [], areas: [] },
      settings: { ...settings, telemetry_enabled: false } },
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
const REF = "0123456789abcdef0123";
// A Pro key whose home the server doesn't count: refused at the daily check, so its date is now and the grace runs.
const COPY = { tier: "pro", pro_has_key: true, pro_active: true, license_tier: "pro", pro_days_left: -1,
               forensics_license_expires: "2026-12-05", license_home_status: "needs_report", license_pay_ref: REF };

run("copy", () => {
  out.copy = {
    needs_report: statusOf(COPY),
    activation_rate: statusOf({ ...COPY, license_home_status: "activation_rate" }),
    last_day: statusOf({ ...COPY, pro_days_left: -13 }),
    removed: statusOf({ ...COPY, license_home_status: "removed" }),           // not a copy: the line as before
    trial: statusOf({ ...COPY, license_is_trial: true }),
    addons: statusOf({ ...COPY, tier: "free", license_tier: "free", addon_key: true, license_addons: ["audio"],
                       addons_licensed: ["audio"], license_home_status: "activation_rate" }),
    lapsed: statusOf({ ...COPY, pro_active: false, pro_days_left: -20, license_home_status: "" }),   // a key that truly expired
  };
  // After its 14 days (pro_active false): the owner's sentence in place of "expired" (2026-12-05), the reason line
  // and the buttons after it as they were; a home the key counts, another refusal, or a Bright Pro key: as before.
  const OVER = { ...COPY, pro_active: false, pro_days_left: -20 };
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
    bright: statusOf({ ...OVER, license_tier: "bright" }),
    reason: card.textContent.includes("This home isn't counted: a licence's first two homes always count"),
    buttons: card._all().filter(n => n.localName === "button" || n.localName === "a").map(n => n.textContent.trim()),
    buttonsCounted: licenceCard(ctxFor({ ...OVER, license_home_status: "" }))._all()
      .filter(n => n.localName === "button" || n.localName === "a").map(n => n.textContent.trim()),
    forensics: forensicsLine(OVER),
    forensicsExpired: forensicsLine({ ...OVER, license_home_status: "" }),
    forensicsBright: forensicsLine({ ...OVER, license_tier: "bright" }),
    pitch: ED.proPitch(OVER),
    pitchExpired: ED.proPitch({ ...OVER, license_home_status: "" }),
    pitchBright: ED.proPitch({ ...OVER, license_tier: "bright" }),
  };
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

// The licence server's side (tests/fixtures/licence_server_13g.json): at each moment the test names (argv[3], ISO
// strings), the Buy links the licence card of a home without a key shows, and the prices the panel says then.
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
        lifetime: ED.proLifetimeLaunch(t) ? ED.PRO_LIFETIME_LAUNCH_PRICE : ED.PRO_LIFETIME_FULL_PRICE, addons };
    }
  } finally { Date.now = realNow; }
});

await flush();
// Written with a callback before exiting: CI cuts a node harness's output at 64 KiB otherwise.
process.stdout.write(JSON.stringify({ out, failures }) + String.fromCharCode(10), () => process.exit(failures.length ? 1 : 0));
